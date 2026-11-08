# Phase 3 — Independent Evaluation & Bounded Live Plan: khảo sát và kế hoạch

**Trạng thái: KHẢO SÁT + ĐỀ XUẤT. Chưa triển khai, chưa gọi API.** Mọi con số “đề xuất” chưa được duyệt.
**Ngày:** 2026-11-03 · **Branch:** `feature/ai-reasoning-improvements` (sau `5fa67c5`).
**Phạm vi:** đọc `AGENTS.md`, roadmap, báo cáo Phase 1/2, runner live và code runtime; không đọc `.env` thật (chỉ `.env.example`); không sửa code, không gọi Gemini/Embedding/Supabase, không commit/push, không bắt đầu Phase 4.
G5b vẫn **BLOCKED / DEFERRED**; development dataset **không** được dùng làm held-out.

## 1. Kết luận ngắn

1. **Chưa có đường chạy live dùng được.** Hai runner hiện có (`run_ai_engine_live_mvp.py`, `run_multipage_ai_engine_e2e.py`) sẽ **không chạy đúng** với code hiện tại (mục 4, F1–F2). Lần chọn rủi ro mới (`generate_selection`, schema enum + quote) **chưa từng được gọi Gemini thật**; các lần live trước dùng schema reasoning cũ. Đây là điều chưa biết lớn nhất của backend.
2. **Smoke test live tối thiểu có thể rất rẻ** (ước tính ≤ ~0,05 USD, ≤ 20 request cho Tier 1) nếu dùng hợp đồng **giả lập** và tách retrieval ra; nó trả lời trực tiếp câu hỏi “Gemini thật có tạo ra lựa chọn rủi ro hợp lệ không”.
3. **Điều kiện chưa đủ để chạy:** chưa có phê duyệt riêng cho live (roadmap bắt buộc), manifest namespace vắng, thư mục artifact riêng tư **không được `.gitignore` bảo vệ**, không có cơ chế che PII, quota thực chưa biết.
4. Phase 3 theo roadmap là phase **đánh giá**, deliverable là tài liệu + rubric + bảng case; **live thực thi cần phê duyệt riêng** (mục 8). Ưu tiên của bạn (Gemini thật hơn benchmark offline) khớp với việc đặt smoke test live làm P0 *sau khi được duyệt*, còn benchmark offline mở rộng là P1.

## 2. Deliverable và tiêu chí nghiệm thu chính thức (nguyên văn roadmap)

| Mục | Nội dung chính thức |
|---|---|
| Mục tiêu | Đo chất lượng thay vì chỉ chạy thêm unit test viết cùng guard |
| Việc 1 | Chốt 5–10 hợp đồng đa dạng được phép dùng trong kho private, nếu có; nếu chỉ có synthetic, báo rõ giới hạn |
| Việc 2 | Rubric do người review gán nhãn: actor-right mapping, conditions, quote/provenance, unsupported inference, câu hỏi hữu ích, retrieval relevance, legal note applicability/unknowns |
| Việc 3 | Offline evaluation trên dữ liệu **chưa dùng để tuning**; thống kê accepted-correct, rejected-incorrect, accepted-incorrect, rejected-correct; sample size và loại lỗi |
| Việc 4 | Đề xuất live evaluation **cụ thể**: clause count, API caps, chi phí dự trù, timeout, stop condition, private artifact storage. **Không thực hiện live call nếu chưa có phê duyệt riêng** |
| Việc 5 | Human review ghi rõ *pending* nếu chưa có; không tự tuyên bố legal validity |
| Deliverable | `docs/ai/PHASE_3_HYBRID_LITE_EVALUATION.md` + rubric + bảng case ẩn danh |
| Gate | Có bằng chứng và hạn chế rõ; biết lỗi nào cần ưu tiên cho demo; **không suy ra stability từ một lần live thành công** |

Tôi không đổi các tiêu chí này. Ghi chú: Việc 3 cần “dữ liệu chưa dùng để tuning”; hiện chỉ có dữ liệu AI tự soạn (development/synthetic), nên kết quả chỉ là *đo hành vi trên synthetic*, không phải độ chính xác trên hợp đồng thật.

## 3. Phân loại P0 / P1

Căn cứ: roadmap (“Phase 3 tối giản nhưng không bỏ đánh giá hành vi”) và ưu tiên của bạn (demo-ready trước 08/11).

| ID | Việc | Loại | Ghi chú |
|---|---|---|---|
| P0-1 | Kế hoạch live cụ thể (Việc 4): số clause, cap, chi phí, timeout, stop condition, nơi lưu artifact — chính là mục 8 | **P0** | Chỉ là kế hoạch; không cần live |
| P0-2 | Đưa một **bộ chạy live có giới hạn** về trạng thái dùng được (chạy offline được, từ chối chạy nếu thiếu cờ) | **P0 nếu được duyệt chạy live** | Cần phê duyệt riêng; xem Q1 |
| P0-3 | Chạy smoke Tier 1 (+ lặp lại vài lần) và ghi kết quả | **P0 nếu được duyệt** | Là bằng chứng Gemini thật; không thay cho đánh giá chất lượng |
| P0-4 | Rubric + bảng case ẩn danh (synthetic) + câu “human review: PENDING” | **P0** | Deliverable chính thức |
| P0-5 | Tài liệu `PHASE_3_HYBRID_LITE_EVALUATION.md`: bằng chứng, hạn chế, lỗi ưu tiên cho demo | **P0** | |
| P1-1 | Tier 2: thêm Embedding + Supabase retrieval 1 clause | P1 (P0 nếu demo cần hiển thị nguồn pháp lý) | Cần manifest và phê duyệt |
| P1-2 | Tier 3: OCR 1 trang giả lập | P1 | Demo có thể dùng PDF số hoặc text |
| P1-3 | Benchmark offline lớn hơn, held-out độc lập (G5b) | P1 / DEFERRED | Chờ dữ liệu của nhóm |
| P1-4 | Người chuyên môn gán nhãn rubric | P1 | Chưa có người |
| P1-5 | Đo ổn định nhiều lần trên mẫu lớn, A/B fraction 1.0 vs 0.6 trên frozen | P1 | Cần held-out |

## 4. Khảo sát đường chạy live

| Thành phần | Nơi cài đặt | Giới hạn mặc định | Cổng chặn / ghi chú |
|---|---|---|---|
| Gemini OCR | `gemini_ocr.py`, `ExtractionRouter` | timeout 30 s, 3 lần thử, ≤ 8192 token đầu ra, PDF số đi đường `DigitalPdfExtractor` (không gọi OCR) | gọi OCR gửi **ảnh hợp đồng** sang Google |
| Query Generator v1 | `gemini_legal_queries.py` | 2048 vào / 384 ra, timeout 30 s, `max_attempts` mặc định 2 (runner đặt 1); 2 request/clause (count + generate) | model từ `GEMINI_LEGAL_QUERY_MODEL` hoặc `GEMINI_MODEL` |
| Embedding | `gemini_embedding.py` | `gemini-embedding-2`, 768 chiều; 2 request/lượt (count + embed) | `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=false` mặc định; phải khớp namespace |
| Retrieval | `HybridRetrievalService` + RPC Supabase | RPC thử lại 3 lần; ≤ 30 query/hợp đồng, ≤ 2 lượt/query; Phase 2 dừng sau 2 lỗi dịch vụ liên tiếp | cần namespace, project đúng |
| Risk Selection | `GeminiLegalReasoner.generate_selection` | 2048 vào / 1024 ra, timeout 30 s, không retry; đếm → `admit` → sinh; `ScreeningBudget` 60 request / 60.000 vào / 30.720 ra | **chưa từng chạy thật** |
| Runtime chung | `GeminiRuntime` | 15 RPM, 50.000 TPM, đồng thời 2 (mặc định, đặt qua env); vượt RPM thì **ngủ chờ**, không báo lỗi | chi phí chỉ ước tính khi cấu hình giá |

### Phát hiện

- **F1 — runner cũ ghi nhận sai kết quả live.** `run_ai_engine_live_mvp.py` giữ bảng chi phí khóa theo `legal_reasoning_*`, còn đường chọn rủi ro mới dùng `risk_selection_count_tokens` / `risk_selection_generation`. `reserve()` của runner ném `live_gemini_budget_exhausted` cho tên lạ, nên lượt chọn rủi ro thất bại fail-closed, dịch vụ rơi về từ khóa, và runner vẫn in `status: completed`. Một lần “live” như vậy sẽ **không chứng minh gì** về Gemini. Cap `MAX_GEMINI_REQUESTS=8` cũng được tính cho luồng cũ (`max_reasoning_clauses=1`). Kết luận smoke test phải kiểm `reasoning_status` bắt đầu bằng `gemini_`, không chỉ `completed`.
- **F2 — tài nguyên vắng.** Thư mục đầu vào/artifact của runner (`backend/tests/fixtures/contracts/review_output/...`) và manifest `backend/.tmp-legal-ingestion/full-run-manifest.json` **không có** trong workspace; runner cũ không chạy được kể cả bước chuẩn bị offline.
- **F3 — artifact riêng tư không được bảo vệ.** `.gitignore` gốc **không** có quy tắc cho `review_output/`, `.tmp-legal-ingestion/` (chỉ `.env`, `tmp/`, `*.log`, `uploads/`); `git check-ignore` xác nhận. Runner ghi `*_raw.json` (có phản hồi mô hình) và report đầy đủ vào đó, trái với câu “ignored artifacts” trong docstring. Rủi ro lộ qua `git add .`.
- **F4 — không có cơ chế che PII.** Không có mã ẩn danh trong `app/`. `DATA_RETENTION.md` yêu cầu tránh gửi dữ liệu cá nhân không cần thiết cho nhà cung cấp, nhưng không có quy trình thực thi. Ảnh/hợp đồng thật trong fixture sẽ chứa tên, CCCD, địa chỉ. → smoke test chỉ dùng **văn bản giả lập**, trừ khi bạn phê duyệt khác.
- **F5 — độ trễ.** Mặc định 15 RPM, vượt thì ngủ. Ước lượng thô (chưa đo): hợp đồng 10 điều khoản ≈ 20 (query) + ~40 (embedding, 1–2 query/điều khoản × 2 lượt × 2 request) + ~30 (chọn rủi ro, ~3/điều khoản) ≈ 90 request → ≥ 6 phút ở 15 RPM; 20 điều khoản và trường hợp xấu có thể ≥ 15 phút. Phase 2 bộ ngắt chỉ đếm lỗi, không giới hạn thời gian. Cần quota thật (Q7) và quyết định xem demo chạy tuần tự hay chạy nền.
- **F6 — mô hình cố định.** Runner đòi `gemini-3.5-flash-lite` và từ chối cấu hình khác; `temperature=None` cho model này. Chưa biết model có khả dụng với khóa của bạn.
- **F7 — giá.** Biến giá trong `.env.example` để trống; runner có bảng giá riêng “checked 2026-11-01” (0,30 / 2,50 USD mỗi triệu token vào/ra cho flash-lite, 0,20 cho embedding). Phải kiểm lại giá hiện hành trước khi duyệt cap chi phí.
- **F8 — chưa biết thật về chọn rủi ro:** schema nộp cho Gemini có được chấp nhận không; `finish_reason`; tỷ lệ `provider_invalid_response`; quote tiếng Việt có khớp từng ký tự (Unicode) không; token đếm thật so với ước lượng bytes/4; windowing thật; độ trễ.

## 5. Điều kiện chạy live an toàn (checklist)

| Điều kiện | Trạng thái hiện tại | Cần làm |
|---|---|---|
| Phê duyệt riêng cho live (roadmap, `AGENTS.md`) | **Chưa có** | Q1 |
| `GEMINI_API_KEY`, `GEMINI_LEGAL_QUERY_MODEL`, `GEMINI_LEGAL_REASONING_MODEL` | Không thể xác minh (không đọc `.env`) | Bạn xác nhận đã đặt; chạy lệnh bằng `!` để khóa không đi qua tôi |
| Embedding live + khớp namespace | Cờ mặc định tắt; runner so khớp model/chiều/chính sách với namespace | Chỉ cần cho Tier 2 |
| Namespace + manifest đã duyệt (hash `5010c311…`, namespace `57c0396b…`, host `fntbymywgrjrdghqmixp.supabase.co`) | Manifest **vắng** | Q5 |
| Supabase (service role) | Chỉ Tier 2; thao tác **chỉ đọc** (RPC search) | Kiểm project/host trước (`AGENTS.md`) |
| Cap request / token / chi phí | Có mẫu trong runner nhưng sai tên thao tác | Mục 8 |
| Timeout, không retry | Provider 30 s, `max_attempts=1`, SDK retry 0 | Giữ |
| Dữ liệu ẩn PII | Không có cơ chế | Dùng văn bản giả lập; Q4 |
| Nơi lưu artifact riêng tư | Không được ignore | Lưu **ngoài repo** (Q3) |
| Log | Runner tắt logging; code chỉ log loại lỗi/category | Kiểm bằng cách grep log + artifact sau chạy |
| Quota thật | Chưa biết (mặc định 15 RPM / 50k TPM) | Q7 |

## 6. Kiểm tra contract-only khi legal retrieval chưa chạy được

Đã có bằng chứng offline ở Phase 2 (retrieval hỏng/rỗng/bị chặn vẫn giữ nguyên risk, câu hỏi, giải thích). Với live, **Tier 1 tách retrieval hoàn toàn**: dùng Gemini thật cho Query Generator và Risk Selection, còn retrieval là đối tượng rỗng (hoặc ném `LegalVectorStoreError`), không cần Embedding/Supabase/manifest. Kiểm tra: không reference, `legal_context_status = no_validated_reference`, mọi risk sinh từ danh mục, quote nguyên văn, `screening_status` khớp độ phủ. Đây cũng là cấu hình demo dự phòng nếu retrieval không sẵn sàng.

## 7. Cách kiểm tra kết quả live (đề xuất, không phải tiêu chí chính thức)

| # | Kiểm tra | Cách |
|---|---|---|
| C1 | Không ngoại lệ; số request thực = sổ ghi = trần | ledger trước-khi-gửi như runner cũ |
| C2 | Mọi risk có quote nằm nguyên văn trong nguồn; từ vựng đóng | dùng lại `risk_report_invariants` (đã có trong test) |
| C3 | Gemini **thật sự** chọn: `reasoning_status` bắt đầu `gemini_` ít nhất ở một điều khoản; ghi riêng tỷ lệ fallback / `provider_invalid_response` / `items_rejected` | đọc DTO + telemetry |
| C4 | Token đếm thật so với ước lượng; `ScreeningBudget` khớp telemetry; không `SCREENING_BUDGET_OVERRUN` | so `screening_coverage` với sự kiện runtime |
| C5 | Contract-only (mục 6) | như trên |
| C6 | Độ trễ từng request và tổng | `latency_ms` trong telemetry |
| C7 | Không rò: log, stdout và file trong repo không chứa văn bản hợp đồng; artifact ở ngoài repo | grep + `git status` |
| C8 | Lặp lại cùng đầu vào ≥ 3 lần: đo biến động (không kết luận độ ổn định từ một lần, theo Gate) | so sánh tập risk giữa các lần |
| C9 | Đối chiếu bằng mắt người của bạn với từng risk (rubric); ghi **PENDING** nếu chưa làm | không có kết luận pháp lý |

Không được suy ra từ đây: độ chính xác trên hợp đồng thật, an toàn pháp lý, G5b.

## 8. Smoke test live tối thiểu — đề xuất (cần phê duyệt riêng)

**Đầu vào:** một hợp đồng **giả lập** 3 điều khoản (đặt cọc có ngoại lệ; chấm dứt có thời hạn báo trước và điều kiện; vào phòng) + 1 điều khoản “trung tính”, soạn từ nội dung không có dữ liệu cá nhân. Tùy chọn T1b: một điều khoản dài (~6.000 ký tự) để thấy windowing và `count_tokens` thật (cross-window chưa từng được xác minh live). Không dùng ảnh/hợp đồng thật, không dùng development dataset làm held-out.

| Tầng | Gọi thật | Trần đề xuất | Ước tính chi phí tối đa* | Điều kiện |
|---|---|---|---|---|
| **T1** (P0) | Query Generator + Risk Selection; retrieval rỗng | ≤ 20 request; 4 điều khoản; timeout 30 s/request; không retry; chạy 3 lần | ≈ 0,02–0,05 USD mỗi lần chạy | Phê duyệt live, khóa Gemini, model khả dụng |
| T1b | thêm 1 điều khoản dài | + ≤ 8 request | + ≈ 0,01 | như trên |
| **T2** (P1) | + Embedding + RPC Supabase **chỉ đọc**, 1 điều khoản, 1 query, ≤ 2 lượt | + ≤ 8 request Gemini, 4–6 RPC | + ≈ 0,01 | manifest, namespace, host đúng; Q5 |
| T3 (P1) | OCR 1 trang giả lập | ≤ 2 request | không đáng kể | ảnh giả lập; Q4 |

\* Ước tính theo bảng giá runner “checked 2026-11-01”; **phải kiểm lại giá trước khi duyệt**, chưa kiểm tra bằng nguồn hiện hành.

**Dừng ngay (stop condition):** trần request hoặc chi phí; lỗi xác thực/quota/`403`/`429` đầu tiên; `provider_invalid_response` liên tiếp 2 lần; bất kỳ vi phạm ngân sách của `ScreeningBudget`; không thấy tệp ledger; thư mục artifact nằm trong repo.
**Lưu trữ riêng tư:** thư mục **ngoài repo**, một thư mục mới cho mỗi lần chạy, ghi một lần (`"x"`); ledger ghi *trước* khi gửi; không lưu phản hồi thô trừ khi cần chẩn đoán (và chỉ ở thư mục đó).
**Cách chạy:** bộ chạy mới, nhỏ, dựa trên `GeminiRuntime`, `ScreeningBudget` và `risk_report_invariants` hiện có; chế độ mặc định chỉ chuẩn bị offline và thoát; chỉ chạy live khi có cờ rõ ràng. Không sửa runner cũ (xem Q8). Kiểm thử bộ chạy bằng đối tượng giả (ghi sổ, trần, từ chối khi thiếu cờ, không ghi vào repo).

## 9. Kế hoạch thực hiện ngắn gọn

Không đổi kiến trúc, không mở rộng RAG, không đổi DTO/schema/DB.

| Bước | Nội dung | Phụ thuộc | Độ phức tạp |
|---|---|---|---|
| 3A | Rubric + bảng case ẩn danh (synthetic) + hợp đồng giả lập; khung `PHASE_3_HYBRID_LITE_EVALUATION.md` | không | S–M (~1 ngày) |
| 3B | Bộ chạy live có giới hạn (offline-first, ledger, trần, stop condition, artifact ngoài repo) + test bằng đối tượng giả | Q3, Q4, Q8 | M (~1–1,5 ngày) |
| 3C | Chạy T1 (+T1b) thật, lặp 3 lần; phân tích C1–C9 | **phê duyệt live (Q1)**, khóa, model | S (~0,5 ngày) |
| 3D | (nếu duyệt) T2/T3 | manifest (Q5) | S–M |
| 3E | Hoàn thiện deliverable: bằng chứng, hạn chế, lỗi ưu tiên cho demo; human review PENDING | 3C | S |

Mốc đề xuất tới 08/11: 3A + 3B xong 05/11 → 3C 06/11 → 3E và sửa blocker demo 07/11 → đệm 08/11. Phase 4 (tích hợp demo) chưa bắt đầu; nếu chỉ còn dư địa nhỏ, T1 là mức tối thiểu có giá trị.

## 10. Quyết định cần bạn phê duyệt

| # | Câu hỏi | Đề xuất của tôi |
|---|---|---|
| Q1 | Cho phép live Tier 1 (+T1b) với trần: ≤ 20 request (+8), ≤ 0,05 USD mỗi lần, 3 lần chạy, timeout 30 s, không retry? | Có, sau khi bộ chạy 3B qua test offline |
| Q2 | Ai chạy: bạn chạy bằng `! python …` (khóa không đi qua tôi) hay tôi chạy khi có phê duyệt ghi rõ? | Bạn chạy; tôi phân tích artifact |
| Q3 | Artifact: lưu ngoài repo (không đổi gì), hay thêm quy tắc `.gitignore` cho thư mục trong repo? | Ngoài repo; không sửa `.gitignore` |
| Q4 | Chỉ dùng hợp đồng giả lập; hợp đồng/ảnh thật chỉ khi bạn phê duyệt riêng và có cách che PII? | Giả lập |
| Q5 | Tier 2: ai có manifest và xác nhận project development (`fntbymywgrjrdghqmixp`) và namespace? | Hoãn đến khi có manifest |
| Q6 | Kiểm lại bảng giá/model hiện hành trước khi chốt cap chi phí? | Có (bạn xác nhận hoặc cho phép tra cứu) |
| Q7 | Quota thật (RPM/TPM/đồng thời) của khóa để đặt `GEMINI_RUNTIME_*`? | Bạn cung cấp; nếu không, giữ 15 RPM |
| Q8 | Bộ chạy mới thay vì sửa hai runner cũ? | Mới, nhỏ; giữ runner cũ nguyên trạng |
| Q9 | Phạm vi đánh giá Phase 3 khi G5b hoãn: rubric + bảng synthetic + human review PENDING, không benchmark lớn? | Có |
| Q10 | Demo có cần hiển thị nguồn pháp lý (nếu có, nâng Tier 2 lên P0) hay chấp nhận contract-only? | Contract-only là mức tối thiểu; Tier 2 nếu còn thời gian |

## 11. Blocker và giới hạn

**Blocker:** (1) chưa có phê duyệt live; (2) manifest namespace vắng, không có thư mục fixture của runner cũ; (3) artifact riêng tư không được ignore; (4) không có quy trình che PII; (5) quota/giá/model khả dụng chưa xác minh; (6) chưa có người chuyên môn cho rubric; (7) G5b, D-12, D-16 vẫn như báo cáo Phase 1–2.
**Chưa kiểm chứng:** mọi hành vi của Gemini với schema chọn rủi ro mới; windowing thật; độ trễ thật; chất lượng retrieval; tích hợp worker/frontend; log toàn bộ ứng dụng (mới kiểm các lời gọi log chứa nội dung bằng grep, thấy chỉ log loại lỗi).
