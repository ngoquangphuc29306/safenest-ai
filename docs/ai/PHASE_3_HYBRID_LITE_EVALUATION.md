# Phase 3 — Independent Evaluation & Bounded Live Plan (DRAFT, offline stage)

**Trạng thái: DRAFT. Tier 1 đã chạy live 3 lượt (do chủ dự án thực thi, 2026-11-03): lượt 1 PASS (API smoke, có caveat), lượt 2 FAIL (lỗi của runner, đã sửa), lượt 3 PASS (API smoke, có caveat) — xem mục 7b, 7d, 7e. Tier 2 đã chạy 5 lượt (2026-11-03): lượt 1 INCONCLUSIVE (Query Generator lỗi HTTP 503, mục 7g); lượt 2 (Query = `gemini-3.5-flash-lite`, case P3-C05) **PASS ở phạm vi API smoke test** (sau đó mục 7i đã sửa offline lỗi cắt 24 đoạn trước xếp hạng và mục 7k đã sửa offline việc gửi mục con thiếu câu dẫn; lượt Tier 2 sau hai bản sửa đã chạy, xem mục 7l; mục 7m: làm rõ prompt `related_quotes` và telemetry runner, offline, chưa có lượt live nào sau thay đổi; mục 7n: phân tích quy kết lỗi retrieval cho Điều 328 BLDS, offline; mục 7o: preflight kiểm tra sự có mặt của Điều 328 trong Supabase, chưa chạy, và bộ nhãn UNREVIEWED; mục 7p: telemetry chẩn đoán xếp hạng retrieval — chưa có lượt live dùng nó; mục 7q: điều tra chất lượng retrieval — lexical AND=0, dense, Query Gate, counterfactual RRF, ma trận quyết định, offline; mục 7r: probe truy vấn cố định đã triển khai offline, đã chạy Plan A bởi chủ dự án; mục 7s: lexical query có nguồn sau cờ OFF, offline; mục 7t: củng cố tích hợp Legal RAG MVP, test end-to-end offline, cờ nối vào factory ứng dụng, chưa có endpoint review) — Gemini Query, Embedding, Supabase search/lexical/load_evidence và Gemini Risk Selection chạy thật (mục 7h). **Chất lượng RAG và hiệu lực/phạm vi áp dụng của nguồn pháp luật CHƯA được xác minh; human review PENDING.** Tier 3 CHƯA chạy.**
Phase 3 **không** được tuyên bố FULL PASS: chưa có đánh giá độc lập. **Human expert review = PENDING. G5b = BLOCKED / DEFERRED.**
Các case ở đây là synthetic do AI viết, chưa ai duyệt, **không phải held-out** và không dùng để kết luận G5b.
**Ngày:** 2026-11-03 · **Branch:** `feature/ai-reasoning-improvements` · Chưa commit.

## 1. Đã triển khai (offline)

| Thành phần | File |
|---|---|
| Kiểm tra định danh pháp lý của query (32 test) | `backend/app/tests/ai/test_legal_identifier_check.py` (sửa tại `gemini_legal_queries.py`, mục 7c) |
| 5 case synthetic, không dữ liệu cá nhân, nhãn `AI_SYNTHETIC_UNREVIEWED` | `backend/app/tests/ai/fixtures/phase3_synthetic/cases.json` |
| Bộ chạy live có giới hạn (Tier 1 và Tier 2), mặc định chỉ preflight offline | `backend/scripts/phase3_live.py` |
| 80 test offline (SDK giả/SDK thật không mạng, retrieval giả, Supabase giả) | `backend/app/tests/ai/test_phase3_live_runner.py` |

Không đổi code production, DTO, schema, database, migration, `AI_PIPELINE.md`; runner cũ giữ nguyên trạng. Runner mới **tái sử dụng** `GeminiLegalQueryGenerator`, `GeminiLegalReasoner.generate_selection`, `GeminiEmbeddingProvider`, `HybridRetrievalService`, `MvpContractReviewService`, `GeminiRuntime` và `risk_report_invariants`; không viết lại pipeline.

## 2. Rubric (3A)

Kiểm tự động = máy chấm được từ report/telemetry. Kiểm người = cần chuyên môn; **PENDING**.

| # | Tiêu chí | Cách kiểm tự động (runner) | Kiểm người |
|---|---|---|---|
| R1 | Query bám nguyên văn điều khoản | cờ `QUERY_SOURCE_TOPIC_UNRESOLVED` / `ISSUE_SUGGESTION_NOT_SOURCE_MATCHED`; query chỉ chạy khi chủ đề khớp nguồn | query có đúng ý điều khoản không: PENDING |
| R2 | Query không chứa legal identifier chưa chứng minh | `QueryGenerationError("unverified_legal_identifier")` → cờ `QUERY_GENERATION_*`; ghi nhận trong report | PENDING |
| R3 | Retrieval đúng namespace/tài liệu/provenance | manifest khớp hash, so cấu hình embedding với namespace, kiểm hàng namespace trong DB (chỉ đọc), `assert_reference_provenance` | liên quan của đoạn tìm được: PENDING |
| R4 | Source-Checked ≠ ValidatedEvidence | báo riêng `validated_references` và `source_checked_references`; test khóa việc không nâng cấp | — |
| R5 | Risk Selection dùng Gemini thật | `GEMINI_VERIFIED` chỉ khi ≥ 1 lời gọi `generate_selection` hoàn tất **và** `reasoning_status` bắt đầu `gemini_`; fallback từ khóa → `FALLBACK_ONLY` | — |
| R6 | Risk type và quote hợp lệ | `assert_closed_vocabulary` (từ vựng đóng, quote nguyên văn, span khớp nguồn) | quote có đúng trọng tâm không: PENDING |
| R7 | Legal observation: quote đúng, index hợp lệ, giữ ngoại lệ | kiểm bởi `validate_risk_selection` (đã có test); runner đếm `legal_observations`. Model **không bắt buộc** tạo note | PENDING |
| R8 | Contract-only còn nguyên khi RAG hỏng/rỗng | `contract_only_ok` (không reference, `no_validated_reference`, có risk khi case kỳ vọng, cờ lỗi retrieval) | — |
| R9 | Phủ sàng lọc, ngân sách, fallback, độ trễ | `screening_coverage`, ledger (kể cả `count_tokens`), telemetry `latency_ms` | — |
| R10 | Phân loại accepted/rejected × correct/incorrect (roadmap) | **Chưa tính được**: cần nhãn đúng/sai do người gán. Hiện chỉ đếm *accepted* (risk được hiển thị) và *rejected* (`items_rejected`, `LEGAL_NOTE_REJECTED`); mục *correct/incorrect* = N/A PENDING | cần người review |

Verdict `CONTROLS_ONLY` (Tier 1): lượt chỉ gồm case đối chứng (kỳ vọng 0 risk) — không thể chứng minh Gemini chọn được rủi ro nơi có rủi ro rõ ràng, nên **không** là PASS; bằng chứng Tier 1 nằm ở lượt có P3-C01.
**Hàng đợi human review (over-flagging):** với P3-C02 (trung tính) và P3-C04 (đối xứng), runner ghi số risk do Gemini chọn và kiểu risk (`issue/risk_type`) vào `human_review_queue`, trạng thái `PENDING_HUMAN_REVIEW`. Số này **không** làm đổi verdict và **không** suy ra đúng/sai từ nhãn synthetic chưa duyệt; người đọc `report_<case>.json` để đánh giá.

Trạng thái từng case do runner gán: `GEMINI_VERIFIED`, `FALLBACK_ONLY`, `RETRIEVAL_VERIFIED`, `BUDGET_EXHAUSTED`, `ABORTED`, hoặc `NOT_RUN`. Chương trình chạy xong **không** có nghĩa PASS; verdict của cả tầng là `PASS` / `FAIL` / `PARTIAL` / `INCONCLUSIVE`.

## 3. Kho case (synthetic, AI viết, chưa duyệt)

| Case | Mô tả | Tier 1 | Tier 2 | Kỳ vọng tối thiểu (chưa duyệt) |
|---|---|---|---|---|
| P3-C01 | 3 điều khoản rõ ràng bất lợi: giữ cọc có dẫn chiếu ngoại lệ, chấm dứt không báo trước, vào phòng không thông báo | contract-only | — | ≥ 1 risk do Gemini chọn |
| P3-C02 | Điều khoản hành chính trung tính (đối chứng báo thừa) | contract-only | — | không bắt buộc risk |
| P3-C03 | Tăng giá/phí đơn phương | contract-only | lỗi retrieval giả (đối chứng contract-only) | không bắt buộc risk |
| P3-C04 | Quyền chấm dứt đối xứng, báo trước 30 ngày (đối chứng qualifier) | contract-only | — | không bắt buộc risk |
| P3-C05 | Hoàn cọc sau khi trừ bồi thường (mục tiêu retrieval) | — | **retrieval thật** | không bắt buộc risk/note |

Giới hạn: ít case, AI tự soạn, không đa dạng thật (5–10 hợp đồng thật của roadmap **chưa có**; chỉ synthetic). Kết quả chỉ nói về hành vi pipeline trên các văn bản này.

## 4. An toàn chạy (3B) và giới hạn chính xác

- **Mặc định offline.** Live cần `--execute-live-authorized` **và** `--out-dir` nằm ngoài repo (bị từ chối trước mọi thứ khác).
- **Giới hạn là THEO TỪNG LƯỢT CHẠY, không có trần tích lũy.** Mỗi lượt là một process riêng, không chia sẻ trạng thái; runner **không** thực thi tổng số request/chi phí qua nhiều lượt. Tổng của phiên (43 request, mục 5) là số **người chạy tự theo dõi**. Hằng `SESSION_CEILING_REQUESTS=80` trước đây đã bị **gỡ** vì dễ bị hiểu nhầm là trần cứng. Trần mỗi lượt: ≤ 40 request, ≤ 0,15 USD (dự báo).
- **Sổ đếm trước khi gửi:** mọi request Gemini (kể cả `count_tokens`) đi qua `Ledger.reserve`; đủ cap request, token vào/ra, chi phí **trước** khi gửi; sau khi chạm cap hoặc điều kiện dừng, không gửi thêm (có test: số lời gọi SDK ≤ cap). Tên thao tác chưa có giá → dừng.
- **Giá và model (dự báo, KHÔNG phải trần hóa đơn):** giá Standard Paid Tier do chủ dự án xác nhận 2026-11-03 (chưa tự đối chiếu lại), USD mỗi triệu token: `gemini-3.1-flash-lite` 0,25 vào / 1,50 ra; `gemini-3.5-flash-lite` 0,30 / 2,50; `gemini-embedding-2` text 0,20 vào. **Cấu hình thực tế hỗ trợ:** Query = `gemini-3.1-flash-lite`, Reasoning = `gemini-3.5-flash-lite`, Embedding = `gemini-embedding-2` (mỗi thao tác được tính theo giá model của chính nó; `.env` không bị đổi). `count_tokens` miễn phí ở nhà cung cấp nhưng runner tính như input (thận trọng). Runner dùng **model thực tế đọc từ môi trường** cho Query/Selection/Embedding (một hàm `resolve_models` duy nhất cho cả preflight lẫn lượt live, có test khớp nhau) và **từ chối chạy** nếu model thiếu hoặc không có trong bảng giá (không áp giá của model khác). Preflight in `models.status`: `READY`, hoặc `BLOCKED_UNSET` / `BLOCKED_UNPRICED`; khi BLOCKED, `plan.cost_usd` và `caps.max_cost_usd` là `null` (không đưa chi phí như đã xác minh), request/token vẫn hiển thị vì không phụ thuộc model. Đây là chi phí **dự báo từ cận trên token**; hóa đơn thật do Google tính và không bị runner giới hạn. Chưa xác minh: token "suy nghĩ" ẩn (nếu có) có cộng vào output tính tiền hay không — `max_output_tokens` chỉ giới hạn phần hiển thị. Chi phí quan sát được (ước tính từ usage) được in cạnh con số đặt trước.
- **Timeout/không retry:** `max_attempts=1` cho Query và Embedding, SDK retry 0, timeout 30 s/request Gemini; Supabase RPC `max_attempts=1`.
- **Không ngủ chờ quota dài:** mọi lần chờ > 5 s ⇒ `ABORTED (quota_wait_exceeds_limit)`. RPM/TPM của project **chưa xác minh** (mặc định 15 RPM / 50.000 TPM); preflight cảnh báo nếu kế hoạch vượt một phút quota.
- **Điều kiện dừng:** cap request/token/chi phí/DB; HTTP 401/403/429 hoặc `provider_rate_limited`; `provider_invalid_response` 2 lần liên tiếp; review ném ngoại lệ bất ngờ; chờ quota > 5 s; thao tác hoặc model không có giá.
- **Database chỉ đọc, có giới hạn:** `ReadOnlyRepository` chỉ cho `search`, `lexical_search`, `exact_lookup`, `load_evidence`, `preflight`; mọi lời gọi ghi bị từ chối; có **trần số lời gọi phương thức** (mục 6). Không tạo namespace, không ingest, không sửa dữ liệu.
- **Không lưu bí mật:** artifact chỉ gồm đếm, category, cờ, telemetry (không có văn bản trả về của mô hình) và report của hợp đồng giả lập; logging bị tắt khi chạy live. Test quét không có khóa API trong artifact.
- **Quy tắc PASS** (kiểm bằng test và mutation): không PASS khi có điều kiện dừng/chưa chạy hết; khi một case không có lời gọi chọn rủi ro thành công (`FALLBACK_ONLY`); khi invariant hoặc kiểm contract-only thất bại; khi case kỳ vọng AI risk mà không có; Tier 1 chỉ gồm đối chứng (`CONTROLS_ONLY`); Tier 2 mà context lấy được không tới bước chọn rủi ro (FAIL) hoặc mọi case live có 0 context (PARTIAL).
- **Kiểm mutation:** gỡ từng chốt làm test tương ứng **đỏ** — 12/12 bị bắt (cap request, phân loại fallback, chặn ghi, chặn chờ quota, kết luận PARTIAL, mọi trạng thái được chấp nhận, CONTROLS_ONLY, trần DB, model không giá, hàng đợi review, preflight dùng model mặc định thay vì model môi trường, hiển thị chi phí khi BLOCKED). Riêng chốt chờ quota bị bắt bằng việc test treo.

## 5. Lệnh đề xuất (chỉ chạy sau phê duyệt riêng, do bạn thực thi)

Bỏ biến `PYTHON_DOTENV_DISABLED` để runtime nạp `.env`. Chạy từ `backend`. Bước 1 chỉ in kế hoạch (0 request); bước 2 là T1a thật.

```powershell
cd E:\project\safenest-ai-limitations\backend
Remove-Item Env:PYTHON_DOTENV_DISABLED -ErrorAction SilentlyContinue
# 1) preflight: không gọi mạng; phải thấy models.status = READY (Query 3.1, Reasoning 3.5, Embedding 2)
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 1 --cases P3-C01
# 2) T1a live (≤ 14 request): chỉ chạy khi có phê duyệt riêng
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 1 --cases P3-C01 --out-dir "$env:LOCALAPPDATA\safenest-phase3" --execute-live-authorized
```

| Lượt | Cap request | Token vào/ra (cận trên đặt trước) | Chi phí tối đa (dự báo)* |
|---|---|---|---|
| T1a `--tier 1 --cases P3-C01` | 14 | 24.576 / 4.224 | ≈ 0,0162 USD (cap 0,0252) |
| T1b `--tier 1 --cases P3-C02 P3-C03 P3-C04` | 14 | 24.576 / 4.224 | ≈ 0,0162 USD (cap 0,0252) |
| T2 `--tier 2 --manifest <đường dẫn> --out-dir …` | 15 | 20.480 / 2.816 | ≈ 0,0118 USD (cap 0,0198) |
| Cộng dồn nếu chạy cả ba (người chạy tự theo dõi; **runner không thực thi**) | 43 | 69.632 / 11.264 | ≈ 0,044 USD |

\* Dự báo cận trên theo giá chủ dự án xác nhận; không phải trần hóa đơn. Lặp lại ≥ 3 lần (Gate) nhân tương ứng, và do người chạy theo dõi.
**Hạn mức:** RPM/TPM của project **chưa xác minh**. Mặc định 15 RPM: kế hoạch Tier 1 đủ 4 case (26 request) sẽ `ABORTED`; vì vậy tách T1a/T1b ≤ 14 request, hoặc đặt `GEMINI_RUNTIME_DEFAULT_RPM` đúng quota.

## 6. Tier 2: namespace, corpus, embedding và giới hạn Supabase

| Mục | Kết quả | Mức bằng chứng |
|---|---|---|
| Manifest repo cũ (`E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json`), đọc chỉ-đọc | tồn tại; `manifest_sha256` = hash đã duyệt (`5010c311…`), tính lại `payload_hash` ra cùng giá trị; `namespace_id` `57c0396b…`; đích `fntbymywgrjrdghqmixp.supabase.co`, môi trường `development`; 5.548 mục kế hoạch | **Đã kiểm chứng offline** (có test chạy trên máy này, tự bỏ qua nếu thiếu file) |
| `VectorNamespace` so với cấu hình embedding của repo | `gemini-embedding-2`, revision `None`, 768 chiều, `gemini-embedding-2-retrieval-v1`, 7.936 token khả dụng: **khớp** mặc định `GeminiEmbeddingSettings` | Offline với giá trị mặc định; cấu hình môi trường thật chưa đọc (không đọc `.env`) |
| Corpus thật sự nằm trong Supabase development, số chunk | Chưa biết | **UNVERIFIED** đến bước chỉ-đọc ở T2 |
| Manifest không sao chép/sửa | đúng; nhận đường dẫn qua `--manifest` | — |
| `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true`, khóa Supabase service role | runner **không** tự bật; người chạy phải đặt | Chưa xác minh |

**Số lời gọi và giới hạn Supabase (Tier 2, kế hoạch mặc định: P3-C03 lỗi giả + P3-C05 retrieval thật):**

| Mục | Giá trị | Thực thi? |
|---|---|---|
| Mỗi lượt retrieval | 2 RPC (`legal_rag_search`, `legal_rag_lexical_search`) + 1–3 SELECT bảng trong `load_evidence`; không `exact_lookup` (query không có định danh) | theo mã repository |
| Số lượt retrieval tối đa | 1 query × 2 lượt (gốc + 1 rewrite) × 1 điều khoản live = 2 | theo `max_retrieval_queries_per_clause=1` và bộ rewrite |
| Preflight chỉ-đọc | 1 RPC `legal_rag_storage_info` + 1 SELECT hàng `legal_rag_namespaces` | có |
| **Trần lời gọi phương thức repository** | 1 + 3 × 2 = **7** (vượt ⇒ `LiveStop`, dừng ngân sách) | **Có (cứng)**, qua `ReadOnlyRepository` |
| HTTP tối đa (cận trên) | 2 + 5 × 2 = **12** | **Không đếm trực tiếp**; do mã repository quyết định số SELECT mỗi phương thức. Không thể giới hạn cứng mà không đổi API production → ghi là giới hạn |
| Retry RPC | 0 (`max_attempts=1`) | có |
| Timeout | 15 s cho PostgREST (client riêng của runner, tạo bằng cùng URL/khóa; mặc định thư viện là 120 s) | có; không đổi `get_supabase_client()` của ứng dụng |
| Ghi dữ liệu | 0; mọi phương thức ghi bị từ chối | có |
| Số dòng trả về | tối đa `POOL_SIZE=40` mỗi nhánh; `load_evidence` ≤ 120 chunk | theo mã repository |
| Chi phí Supabase | không tính vào dự báo; chưa xác minh | — |

**Giới hạn vận hành đề xuất:** chạy T2 một lần với đúng 2 case mặc định, không lặp lại cho đến khi xem kết quả; ngừng nếu preflight báo `BLOCKED`. Tier 2 vẫn **BLOCKED** cho đến khi bước chỉ-đọc live xác nhận corpus. Nếu mọi case live trả 0 context ⇒ verdict `PARTIAL`, không PASS.

## 7. Kết quả

**Offline (test, SDK/retrieval giả — không chứng minh Gemini hay Supabase thật):** xem mục 8; không có kết quả nào trong đó nói về Gemini hay Supabase thật.
**Live:** Tier 2 = ĐÃ CHẠY 2 lượt (lượt 1 INCONCLUSIVE, mục 7g; lượt 2 PASS API smoke với RETRIEVAL_VERIFIED nhưng chất lượng RAG chưa xác minh, mục 7h); Tier 1 = ĐÃ CHẠY 3 lượt (lượt 1: PASS API smoke; lượt 2: FAIL do lỗi vòng đời client của runner; lượt 3: PASS API smoke; chi tiết mục 7b/7d/7e; mỗi PASS chỉ là API smoke, sàng lọc INCOMPLETE) · Tier 3 (OCR) = NOT PLANNED IN CODE (chỉ kế hoạch: một trang synthetic → Gemini OCR → trích xuất → report; ưu tiên sau T1/T2, cần phê duyệt riêng, không có runner).
Các lỗi cần ưu tiên trước demo (từ khảo sát, chưa có dữ liệu live): (1) Gemini có chấp nhận schema chọn rủi ro mới và trả quote nguyên văn không; (2) hạn mức 15 RPM làm hợp đồng nhiều điều khoản bị chờ/abort; (3) corpus Supabase có context nào cho điều khoản đặt cọc/bồi thường không; (4) D-12, D-16 vẫn chưa giải quyết.

## 7b. Kết quả live T1a lượt 1 (2026-11-03) — phân tích artifact

Nguồn: `result.json`, `report_P3-C01.json`, `ledger.jsonl` của lượt `phase3_tier1_20261103T065004Z_23d501a0` (ngoài repo, do chủ dự án chạy). Một lượt, một case, nhiều giới hạn bên dưới; **không suy ra độ ổn định**.

**Điều đã được chứng minh (live):** Risk Selection của Gemini (`gemini-3.5-flash-lite`) chạy thật 3/3 lượt, trả JSON đúng schema, 2 risk được nhận (termination, privacy), quote nguyên văn (invariants OK), mỗi lượt ≈ 0,9 s, 612–642 token vào. 12/14 request; chi phí quan sát ≈ 0,0022 USD so với dự báo 0,0162 (dự báo thận trọng gấp ~7 lần).

**Điều chưa đạt:** Query Generator (`gemini-3.1-flash-lite`) không cho query dùng được ở cả 3 điều khoản; Điều 1 có một item bị loại nên điều khoản đặt cọc không có risk; `screening_status = incomplete` (2/3). Runner báo `PASS` vì tiêu chí PASS hiện chỉ đo "Gemini chọn rủi ro thành công", không đo độ đầy đủ.

| Điều khoản | Query Generator | Bản chất lỗi | Bằng chứng |
|---|---|---|---|
| Điều 1 (đặt cọc) | HTTP **503** sau 5,5 s | lỗi provider (HTTP) | telemetry: `provider_unavailable`, 503; cờ `QUERY_GENERATION_PROVIDER_UNAVAILABLE` |
| Điều 2 (chấm dứt) | HTTP **504** sau 29,1 s | lỗi provider (HTTP; chạm timeout 30 s của client) | telemetry: 504; cùng cờ |
| Điều 3 (vào phòng) | HTTP thành công, 11,5 s, 124 token ra | **bị validator của ta từ chối** (`unverified_legal_identifier`), không phải lỗi provider | telemetry `success`; cờ `QUERY_GENERATION_UNVERIFIED_LEGAL_IDENTIFIER` |

Runner đặt `max_attempts=1` cho Query Generator nên 503/504 không được thử lại; mặc định production là 2.

**Điều 3 — nguyên nhân gốc đã xác minh một phần.** Artifact **không lưu** văn bản query nên không biết chính xác chuỗi nào bị chặn. Đã xác minh bằng chạy offline: biểu thức `_REFERENCE` trong `gemini_legal_queries.py` có nhánh `\b(?:bộ luật|luật)\s+[A-ZÀ-Ỹ]` được biên dịch với `re.IGNORECASE`, nên `[A-ZÀ-Ỹ]` khớp cả chữ thường: câu hỏi bình thường như "Pháp luật quy định thế nào về việc chủ nhà vào phòng…?" bị coi là chứa định danh pháp lý (khớp `luật q`); tương tự "luật pháp", "luật dân sự", "pháp luật về". Đây là lỗi logic nội bộ (dương tính giả), không phải do Gemini bịa số hiệu. Chưa xác minh rằng chính mẫu này đã kích hoạt ở lượt T1a (nhánh `điều|khoản \d+` cũng có thể xảy ra vì tiêu đề điều khoản "Điều 3" nằm trong prompt).

**Điều 1 — item bị loại (`AI_RISK_ITEM_REJECTED`, `items_rejected`).** Artifact **chỉ lưu số đếm**, không lưu mã lý do hay quote, nên nguyên nhân chính xác **chưa xác minh**. Chạy validator thật offline trên các lựa chọn hợp lý cho điều khoản này cho thấy các lý do loại có thể xảy ra, đều là đúng thiết kế (không nới): quote ngắn lặp lại trong điều khoản ("đặt cọc" xuất hiện 2 lần → `quote_unmatched_or_ambiguous`); quote có dấu chấm cuối không tồn tại nguyên văn → cùng mã; mệnh đề ngoại lệ cùng câu với rủi ro được đưa vào `related_quotes` → `item_structure_invalid`. Enum `issue_code`/`risk_type` sai thì cả phản hồi bị từ chối theo schema (khi đó là `provider_invalid_response`, không xảy ra ở đây), nên enum không phải nguyên nhân. Lưu ý: không có risk từ khóa thay thế vì lỗi Query Generator làm mất chủ đề gợi ý, nên cơ chế quét từ khóa không có gì để bám (chỉ `price_change` luôn được quét).

**Độ trễ 52 s:** query ≈ 48,1 s (gồm 34,6 s chờ hai lỗi provider và 11,5 s cho lần thành công duy nhất), chọn rủi ro ≈ 3,9 s. Ngoại suy thô (chỉ từ 1 lượt, **UNVERIFIED**): 20 điều khoản có thể mất ≈ 35 s cho chọn rủi ro nhưng 4–10 phút cho giai đoạn query nếu provider vẫn chậm/lỗi, chưa tính embedding và Supabase; kèm giới hạn RPM 15 sẽ buộc chia lượt hoặc chạy nền.

**Kế hoạch sửa tối thiểu (đề xuất, chưa thực hiện):**

| Mức | Việc | Ghi chú |
|---|---|---|
| P0 | Sửa dương tính giả của `_REFERENCE` (không để `IGNORECASE` làm `[A-ZÀ-Ỹ]` khớp chữ thường) + test phủ định cho "pháp luật quy định/luật pháp/pháp luật về" và test khẳng định vẫn chặn "Điều 3", "khoản 2", "Luật Nhà ở", "Nghị định 100/2024" | Sửa production nhỏ, đúng ranh giới; không nới kiểm tra thật |
| P0 | Runner lưu bằng chứng cho lượt sau: mã lý do loại từng item (chạy lại `validate_risk_selection` trên chính candidate, chỉ lưu mã và số lần xuất hiện quote), và tùy chọn lưu phản hồi thô của hợp đồng giả lập vào thư mục riêng ngoài repo | Không dữ liệu cá nhân (synthetic); không cần sửa production |
| P0 | Tách trong kết quả runner: `api_verification` (Query, Selection) và `screening_completeness`; verdict "PASS" kèm `caveats` (ví dụ `screening_incomplete`, `query_generation_failed:3/3`) | Chỉ sửa script; tránh hiểu PASS là sàng lọc đầy đủ |
| P0 (quyết định của chủ dự án) | Với Tier 2, Query Generator phải cho ≥ 1 query hợp lệ: chạy lại T1a một lần sau hai bản sửa trên; nếu 503/504 lặp lại thì đổi `GEMINI_LEGAL_QUERY_MODEL` sang `gemini-3.5-flash-lite` (đã có giá; Selection chạy ổn định ở model này) | `.env` do chủ dự án quyết định; 3 mẫu là chưa đủ để kết luận model nào ổn định |
| P1 | Nếu bằng chứng cho thấy quote bị loại vì lặp/không duy nhất: thêm vào prompt rằng quote phải xuất hiện đúng một lần trong điều khoản và không kèm dấu câu cuối (không đổi validator) | chỉ sau khi có mã lý do thật |
| P1 | Khi Query Generator lỗi, vẫn quét từ khóa mọi chủ đề thay vì chỉ `price_change` | thay đổi thiết kế Phase 1; cần duyệt |
| P1 | Loại riêng query có định danh thay vì bỏ cả lượt sinh; bộ ngắt (circuit breaker) cho Query Generator sau 2 lỗi provider liên tiếp, như đã làm cho retrieval | giảm độ trễ khi provider lỗi |

Thiếu bằng chứng (không suy đoán): nội dung query bị chặn ở Điều 3; mã lý do loại item ở Điều 1; có phải 503/504 là tạm thời hay đặc thù model `gemini-3.1-flash-lite`; phân bố độ trễ thật; hành vi khi `max_attempts=2`.

## 7c. Sửa có phê duyệt sau T1a lượt 1 (offline; lượt 3 sau đó đã chạy live)

Phạm vi được duyệt: P0-1 (dương tính giả `_REFERENCE`), P0-2 (diagnostics), P0-3 (tách verification/completeness). **Không** đổi model, không nới validator, không đổi quy tắc xác thực quote, không đổi DTO/schema/DB/`AI_PIPELINE.md`/`.env`; T1a **chưa** chạy lại.

**Task 1 — `_REFERENCE` (`gemini_legal_queries.py`, 18 dòng thêm, 3 bớt).** `re.IGNORECASE` toàn biểu thức làm `[A-ZÀ-Ỹ]` khớp chữ thường; bỏ cờ toàn cục sẽ làm mất các dạng cần bắt, nên khoanh phạm vi theo từng nhánh:
- Dạng có số hoặc cố định ("Điều 3", "khoản 2", "điểm a", số hiệu `10/2023/QH15`, "Nghị định/Thông tư/Quyết định + số", "bộ luật + từ bất kỳ") giữ không phân biệt hoa thường qua nhóm `(?i:…)`.
- Tên luật viết hoa ("Luật Nhà ở") bắt theo chữ hoa, **loại trừ** "pháp luật"/"Pháp luật" đứng trước (nên "pháp luật Việt Nam" không bị chặn).
- Tên luật viết thường chỉ bị bắt khi theo sau là một chủ đề luật đã biết (nhà ở, dân sự, đất đai, xây dựng, kinh doanh bất động sản, cư trú, hôn nhân và gia đình, thuế, lao động, hình sự, công chứng, bảo vệ quyền lợi người tiêu dùng, phòng cháy và chữa cháy).
- Các nhánh có tên nhóm (`article`, `point`, `document_number`, `code_name`, `decree`, `law_name_capitalised`, `law_name_known_subject`) để diagnostics biết **loại** định danh nào khớp mà không sao chép luật.
- Kết quả: 12 câu thông thường (gồm "pháp luật quy định", "luật pháp", "pháp luật về", "luật sư") không bị chặn (biểu thức cũ chặn nhầm 9/12); 15 định danh thật (gồm "Điều 3", "khoản 2", "Luật Nhà ở", "luật nhà ở", "Nghị định 100/2024") vẫn bị chặn và gắn đúng nhóm; qua `generate()` vẫn trả `unverified_legal_identifier`; một query có định danh vẫn làm cả lượt sinh bị từ chối (contract không đổi).
- **Trade-off (nêu rõ):** regex không nhận diện được mọi tên luật viết thường. Tên luật viết thường **ngoài** danh sách chủ đề sẽ lọt (ví dụ "luật bảo hiểm"). Đó là từ chủ đề chứ không phải số hiệu/tiêu đề, và query chỉ dùng để truy xuất, không hiển thị. Muốn fail-closed tuyệt đối thì phải chặn mọi "luật + từ", tức quay lại đúng lỗi dương tính giả của T1a; cách đáng tin cậy hơn là kiểm tra theo kho tên văn bản của corpus (P1, cần dữ liệu).

**Task 2 — diagnostics (`phase3_live.py`).**
- *Item bị loại:* `RecordingReasoner` chạy lại **chính** `validate_risk_selection` của production trên cùng candidate và đối số mà dịch vụ dùng, rồi ghi số item đề xuất/bị loại, số note bị loại và **mã lý do ổn định** (`quote_unmatched_or_ambiguous`, `quote_in_heading`, `quote_outside_window`, `quote_has_edge_whitespace`, `quote_source_hash_missing`, `item_structure_invalid`). Không sao chép quy tắc, không lưu quote.
- *Query bị loại/lỗi:* `RecordingGenerator` ghi kết quả từng lời gọi: `outcome`, `category` của `QueryGenerationError` và `group` (`provider_http`, `validator_rejection`, `token_budget`, `other`). `InspectingModels` đọc phản hồi query **trong bộ nhớ** bằng schema `_Candidate` và `_REFERENCE` của production, chỉ ghi `identifier_groups` (nhóm khớp, ví dụ `article`), số query và trạng thái parse. Không lưu văn bản query, quote, prompt hay lỗi thô của provider.
- *Lưu phản hồi thô:* mặc định **tắt**. Chỉ bật bằng `--capture-raw-synthetic`: ghi `raw_NN_<query|reasoning>.json` vào `<run>/raw_synthetic` (ngoài repo, bắt buộc như mọi artifact), chỉ cho các case synthetic của runner này.
- *Giới hạn:* nếu không bật chế độ thô thì không biết **chuỗi** cụ thể nào bị chặn, chỉ biết nhóm; mã lý do loại item lấy được hoàn toàn từ giao diện hiện có nên không cần sửa production.

**Task 3 — tách verification và completeness (chỉ runner, không đổi DTO).** Mỗi case và cả lượt có:
- `api_verification.query_generation` và `api_verification.risk_selection`: `VERIFIED` / `FAILED` / `PARTIAL` / `NOT_RUN` (VERIFIED nghĩa là mọi lời gọi có kết quả hợp lệ; một điều khoản trung tính được trả về 0 query vẫn là phản hồi hợp lệ).
- `screening_completeness`: `COMPLETE` / `INCOMPLETE` / `NOT_RUN` (lấy từ `screening_status` của report).
- `retrieval_verification`: `VERIFIED` (có query hợp lệ **và** context thật tới bước chọn rủi ro) / `PARTIAL` / `FAILED` (retrieval lỗi dịch vụ/dữ liệu, 0 context) / `NOT_RUN` (không phải case live, hoặc không có query dùng được).
- `caveats` có cấu trúc: `query_generation_failed` (số điều khoản, nhóm, category), `no_usable_queries`, `screening_incomplete` (số điều khoản và lý do), `risk_items_rejected` (số item và mã).
- `verdict` giữ nguyên ý nghĩa cho smoke test API và nay kèm `verdict_scope = API_SMOKE_TEST_ONLY` và `ai_backend_readiness = NOT_ASSESSED`: **không** có đường nào đánh dấu cả AI Backend READY. Với đầu vào giống T1a, bộ test cho kết quả `PASS` + `screening_completeness INCOMPLETE` + đủ bốn caveat.
- Tier 2: không bao giờ VERIFIED khi chưa có query hợp lệ và context thật tới bước chọn rủi ro; nếu mọi case live không có query dùng được ⇒ verdict `INCONCLUSIVE` (`no_usable_queries_for_live_retrieval`); verdict từ chối `retrieval_claim_not_supported` nếu một khẳng định retrieval không khớp trạng thái query/retrieval.

**Phát hiện khi chạy gate:** test CLI mới gọi `main()` làm `logging.disable(CRITICAL)` rò sang test khác (3 test upload hỏng); đã sửa trong test bằng cách vô hiệu hóa lời gọi đó. Không phải lỗi runner (logging chỉ bị tắt khi chạy live).

**Kiểm mutation:** 7 chốt mới (mã lý do bị bỏ, completeness luôn COMPLETE, retrieval luôn VERIFIED, bỏ chốt "không có query", bỏ chốt khẳng định retrieval, bỏ phân nhóm lỗi query, tuyên bố READY) làm test đỏ; một chốt ban đầu không bị bắt (khẳng định retrieval) nên đã bổ sung test và bắt được. Biểu thức `_REFERENCE` cũ làm các test âm tính đỏ (9/12 câu).

**Lệnh T1a lặp lại:** như mục 5; `--capture-raw-synthetic` (tùy chọn) để xem chuỗi thật; đã được dùng cho lượt 2–3 (mục 7d, 7e).

## 7d. T1a lượt 2 FAIL — lỗi của runner, đã sửa (offline)

Lượt `phase3_tier1_20261103T073947Z_d8967ea0`: 6/14 request, cả 6 là `count_tokens` lỗi ngay (0–31 ms, không có HTTP status): Query → `provider_request_rejected`, Selection → `provider_unknown`; không có lời gọi sinh nào; FALLBACK_ONLY, verdict FAIL. **Đây không phải lỗi quota hay Google.**

**Nguyên nhân gốc: VERIFIED (tái hiện offline với SDK thật `google-genai 2.33.0`, không gửi request).** Bản diagnostics thêm `_google_models()` trả về `genai.Client(...).models` rồi bỏ đối tượng `Client`. `Client.__del__` gọi `close()`, đóng HTTP client mà `.models` dùng chung; CPython thu hồi `Client` ngay khi hàm trả về. Mọi request sau đó ném `builtins.RuntimeError: Cannot send a request, as the client has been closed.` từ `httpx.Client.send`, trước khi có I/O: vì vậy 0 ms và không có HTTP status. Bộ phân loại của Query map lỗi không có status thành `provider_request_rejected`, bộ của Selection thành `provider_unknown`. Ở lượt 1, provider tự tạo và **giữ** `Client` (`self.client`), nên không gặp lỗi. Bằng chứng: probe offline cho thấy giữ `Client` → HTTP client mở; chỉ giữ `.models` → sau GC đóng, request ném đúng `RuntimeError` trên.

**Sửa (chỉ runner, nhỏ nhất):** `_google_client()` trả về `Client`; `InspectingModels` giữ tham chiếu `owner` tới `Client` suốt vòng đời provider. Request, timeout, retry và kết quả không đổi.

**Test hồi quy (SDK thật, không mạng):** chỉ giữ `.models` thì SDK đóng kết nối (ghi lại hành vi gây lỗi); pipeline của runner sau `gc.collect()` vẫn giữ kết nối mở cho cả Query và Selection (đỏ trước khi sửa, xanh sau khi sửa); tùy chọn HTTP của runner (`api_version`, `timeout`, `retry_options`) trùng với client provider tự tạo; wrapper chuyển nguyên tham số, trả về đúng đối tượng phản hồi, ném lại đúng đối tượng lỗi kể cả khi phản hồi không parse được.

**Giới hạn:** test offline chứng minh vòng đời và tham số khớp với đường đã chạy ở lượt 1, không chứng minh lời gọi mạng thật; cần một lượt live mới để xác nhận.

## 7e. T1a lượt 3 (PASS API smoke) và cổng vào Tier 2 — phân tích artifact, offline

Artifact: `phase3_tier1_20261103T081313Z_523fb63d` (ngoài repo). Phân tích bằng cách đối chiếu artifact với mã production, phát lại cổng ràng buộc bằng hàm production và chứng minh đường đi bằng fake có đo đếm; **không gọi Gemini/Supabase**, không sửa production.

**Kết quả đã quan sát (live):** Query Generation 3/3 hợp lệ (mỗi lần 3 query, `identifier_groups` rỗng, phản hồi 1,1–1,4 s so với 5,5–29 s ở lượt 1, tức 503/504 trước đó là tạm thời); Risk Selection 3/3; 12/14 request; 15,9 s; không lỗi provider; token 4.680 vào / 598 ra; chi phí quan sát ≈ 0,0025 USD (dự báo 0,0162). Item: 3 đề xuất, 2 nhận (`privacy/discretion`, `termination/discretion`), 1 bị loại `item_structure_invalid`; `screening_completeness = INCOMPLETE` (1/3, `items_rejected`); `retrieval_verification = NOT_RUN`. Cờ `AI_RISK_SELECTION_UNVERIFIED`; contract-only OK. Chưa thể khẳng định riêng sửa regex là nguyên nhân (một mẫu, khác phản hồi lượt 1) — chỉ có thể nói lỗi dương tính giả không tái diễn.

**Query: sinh ra → qua cổng → tới retrieval (9 query):**

| Giai đoạn | Số query | Giải thích (đã tái hiện bằng `_bind_legacy_query` và `_QUERY_TOPICS` của production, khớp artifact 4/2/3) |
|---|---|---|
| Gemini sinh | 9 (3 mỗi điều khoản) | |
| `source_blocked` | 4 | cổng yêu cầu **mọi chủ đề nêu trong query** phải có trong nguyên văn điều khoản: Điều 1 một query nêu `compensation` (điều khoản không chứa cụm bồi thường); Điều 2 một query nêu `landlord_obligation`; Điều 3 hai query nêu `termination` (khớp do cụm "thông báo trước"/"báo trước") hoặc `landlord_obligation` |
| Đủ điều kiện | 5 | |
| `budget_blocked` | 2 | `max_retrieval_queries_per_clause=1`: query đủ điều kiện thứ hai của Điều 1 và Điều 2 bị bỏ vì trần, đúng thiết kế |
| Tới `retrieve()` (kết quả `abstain`) | 3 | mỗi điều khoản đúng một query; `EmptyRetrieval` trả rỗng ⇒ relevance `insufficient`, 0 candidate |

**Phân loại:** `source_blocked` và `budget_blocked` là hành vi đúng thiết kế, không phải lỗi của Gemini hay runner. Hai điểm cần lưu ý cho Tier 2: (1) trần 1 query/điều khoản bỏ 2/5 query đủ điều kiện (40%) — đánh đổi ngân sách (bản kế hoạch dự toán 1 query × 2 lượt), nâng trần cần duyệt vì tăng request; (2) mẫu `termination` coi "báo trước/thông báo trước" là chủ đề chấm dứt nên một query hợp lệ về vào phòng ở Điều 3 bị chặn (dương tính giả của heuristic chủ đề, **P1**, không phải blocker).

**Empty Retrieval invocation: VERIFIED (suy ra từ artifact và mã, không có bộ đếm trực tiếp).** Kết quả `abstain` chỉ được ghi sau một lần gọi `retrieve()`/`expand()`; cả 3 lần đều có `relevance_grade=insufficient`, 0 candidate và **không** có cờ `RETRIEVAL_SERVICE_UNAVAILABLE`/`RETRIEVAL_DATA_INVALID`, nên `EmptyRetrieval` đã được gọi và trả rỗng ba lần. Bộ test fake có đo đếm xác nhận cùng đường đi (số query tới `retrieve()` khớp số attempt không bị chặn).

**`item_structure_invalid` ở Điều 1: nguyên nhân cụ thể UNVERIFIED** (không lưu candidate gốc, `raw_capture = OFF`). Suy luận được từ số liệu: 3 item đề xuất trên 3 lời gọi, 2 được nhận ở Điều 2–3 và Điều 1 không nhận được item nào ⇒ Điều 1 có đúng một item và nó bị loại; vì vậy nhánh "trùng (focus, risk_type)" bị loại trừ. Validator production chỉ trả mã này khi: focus nằm cùng đơn vị với một related quote; hai related quote cùng đơn vị; hoặc `possible_conflict` không có related. **Không xác định được** nhánh nào nếu không có candidate. Để biết: chạy lại với `--capture-raw-synthetic` (dữ liệu synthetic, ngoài repo). Không nới validator.

**Đường P3-C05 chứng minh bằng fake có đo đếm (offline):**
- Gemini gợi ý chủ đề `deposit`; query nêu thêm `compensation` bị cổng chặn; trong hai query hợp lệ chỉ query đầu tới `retrieve()` (trần 1); context trả về qua kiểm nguồn và **tới Risk Selection** (`references_passed_to_selection ≥ 1`); `retrieval_verification = VERIFIED`, `ValidatedEvidence` không bị lẫn với Source-Checked.
- Khi mọi query bị cổng chặn: `retrieve()` không được gọi, `retrieval_verification = NOT_RUN`, caveat `queries_blocked_before_retrieval`, verdict `INCONCLUSIVE`.
- Runner nay ghi thêm `query_gate` (số query sinh, số lần tới retrieval, đếm theo `attempt_outcomes`) để lượt live sau thấy ngay.

**Đường Tier 2 qua `execute_live` với fake (không mạng):** thứ tự đọc chỉ-đọc đúng (RPC `legal_rag_storage_info`, rồi SELECT hàng `legal_rag_namespaces`, rồi RPC `search`/`lexical_search`); mọi tên RPC nằm trong danh sách chỉ-đọc; số lời gọi phương thức repository ≤ trần 7 (kế hoạch mặc định) / 7 cho một điều khoản live; ghi = 0; `count_tokens` và `embedding` của Embedding đều đi qua sổ đếm; request ≤ cap. Không thay đổi API production. Giới hạn: bảng candidate rỗng nên các SELECT của `load_evidence` không được thực thi (đã có test repository riêng).

**Báo cáo riêng:**

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Gemini Query Generation | **VERIFIED** (3/3, một lượt) | telemetry + `query_diagnostics`; không lỗi provider/validator |
| Gemini Risk Selection | **VERIFIED** (3/3, một lượt) | telemetry + `selection_diagnostics`; 2 risk hợp lệ, invariants OK |
| Empty Retrieval invocation | **VERIFIED** (suy ra, 3 lần) | 3 `abstain`, relevance `insufficient`, không cờ lỗi retrieval |
| Sàng lọc đầy đủ | **KHÔNG** (INCOMPLETE 1/3) | 1 item bị loại, nguyên nhân cụ thể UNVERIFIED |
| Tier 2 live readiness | **READY cho một lượt chỉ-đọc về mặt code/đường đi; chưa READY để tuyên bố retrieval hoạt động** | các cổng offline ở trên đều qua |

Điều kiện còn lại trước Tier 2 (không phải lỗi code): (a) chủ dự án đặt `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true`, khóa Supabase service role và URL đúng project (chưa xác minh, không đọc `.env`); (b) phê duyệt riêng; (c) chưa biết corpus có trong DB, quyền RPC cho service role, và liệu query thật của Gemini cho P3-C05 có vượt cổng chủ đề hay không (nếu chỉ gợi ý `deposit` mà query nêu `compensation` thì bị chặn — rủi ro thực, kết quả sẽ là `INCONCLUSIVE`, không phải PASS). Không kết luận gì về chất lượng retrieval.

## 7f. Cổng trước Tier 2 live (offline, 2026-11-03) — chưa gọi Gemini/Supabase

Chỉ đọc cấu hình bằng chính cơ chế nạp `.env` của runtime (không in giá trị; chỉ in có/không, tên model và các tham số embedding không bí mật), cộng với test offline. Không có request mạng nào (`live_requests_made = 0`).

**Kết luận: Tier 2 live = BLOCKED, vì hai blocker cấu hình do chủ dự án xử lý (không phải lỗi code):**

| # | Blocker | Bằng chứng | Cách gỡ (của chủ dự án) |
|---|---|---|---|
| 1 | `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED` không phải `true` | preflight: `config_present = false` | đặt `true` cho lượt Tier 2 (runner cố ý không tự bật) |
| 2 | **Cấu hình embedding trong môi trường KHÔNG khớp namespace**: `GEMINI_EMBEDDING_MODEL_REVISION` đang được đặt thành `gemini-3.1-flash-lite` (tên model của Query), trong khi namespace có `model_revision = None` | so sánh từng trường: model, chiều 768, policy, token khả dụng 7.936 đều khớp; chỉ revision lệch. Lượt live sẽ dừng fail-closed ở `embedding_namespace_configuration_mismatch` **trước khi** có request Gemini nào | bỏ (hoặc để trống) `GEMINI_EMBEDDING_MODEL_REVISION`; không sửa namespace |

**Lỗi preflight đã sửa (runner, P0 vì làm preflight báo sai):** bản trước kiểm khớp namespace bằng **giá trị mặc định trong mã** chứ không bằng môi trường, nên báo `MANIFEST_VERIFIED_OFFLINE` trong khi lượt live sẽ bị từ chối ở blocker 2. Nay `_namespace_report` dùng `GeminiEmbeddingSettings.from_env()` (đúng như `execute_live`), preflight có thêm `readiness` (`READY_FOR_READ_ONLY_LIVE_ATTEMPT` hoặc `BLOCKED` kèm danh sách `blockers`), và trạng thái corpus luôn là `DATABASE_CORPUS_UNVERIFIED`. Có test: mỗi thiếu sót credential (cờ embedding, khóa service role, URL sai host/rỗng, khóa Gemini), cấu hình embedding lệch namespace và manifest sai đều cho `BLOCKED`; READY cũng không in khóa hay URL; mutation (kiểm bằng mặc định; luôn READY) bị test bắt.

**1. Preflight:** BLOCKED (bảng trên). **2. Model & credentials:** Query `gemini-3.1-flash-lite`, Reasoning `gemini-3.5-flash-lite`, Embedding `gemini-embedding-2`, cả ba **có giá** (READY); khóa Gemini có; khóa service role có; URL Supabase **đúng host development đã duyệt**; cờ embedding live **chưa bật**; embedding **lệch** namespace ở revision. **3. Manifest & namespace:** hash `5010c311…`, `namespace_id` `57c0396b…`, đích development: **MANIFEST_VERIFIED_OFFLINE** (so với cấu hình môi trường, không chỉ mặc định). **4. Corpus trong Supabase:** **DATABASE_CORPUS_UNVERIFIED** — manifest khớp không chứng minh dữ liệu đã nằm trong DB.

**Bước chỉ-đọc riêng (đề xuất, chưa làm, cần phê duyệt):** lượt Tier 2 tự bắt đầu bằng hai lời gọi chỉ-đọc trước mọi request Gemini: RPC `legal_rag_storage_info` và SELECT hàng `legal_rag_namespaces` (so khớp hàng với manifest); sai ⇒ dừng, 0 request Gemini, 0 chi phí. Như vậy có thể coi đây là "READ-ONLY LIVE CHECK" tích hợp. Chỉ khi muốn kiểm tra riêng không đụng Gemini, cần thêm chế độ `--db-check-only` (S; chưa có). Cả hai cách chỉ xác nhận hàng namespace và phiên bản lưu trữ; **không** đếm chunk. Số chunk/context chỉ lộ qua kết quả retrieval của P3-C05.

**5. Đường P3-C05 (mức bằng chứng):**

| Bước | Mức |
|---|---|
| Gemini sinh query đúng chủ đề deposit | **Cần live**: lượt 3 cho thấy Gemini sinh query hợp lệ cho đặt cọc; chưa có dữ liệu riêng cho P3-C05 |
| Query vượt cổng chủ đề | **VERIFIED OFFLINE** bằng hàm production: query nêu `deposit` (+ `compensation` nếu Gemini gợi ý cả hai; điều khoản chứa cả hai cụm) vượt cổng; nếu chỉ gợi ý `deposit` thì query nêu `compensation` bị chặn (đã có test cả hai hướng); kết quả thực phụ thuộc phản hồi Gemini |
| Query tới `HybridRetrievalService.retrieve()` | **VERIFIED OFFLINE** (fake đo đếm: đúng một query, trần 1) |
| Embedding bằng `gemini-embedding-2` | cấu hình/giá/sổ đếm **VERIFIED OFFLINE**; lời gọi thật **cần live** (và blocker 1–2) |
| Vector + lexical đúng namespace | **VERIFIED OFFLINE** (`HybridRetrievalService` từ chối provider lệch namespace; RPC `search`/`lexical_search` nhận `namespace_id` và namespace, có test `test_repository_calls_scoped_lexical_and_exact_rpcs`); dữ liệu thật **cần live** |
| Mở rộng context + kiểm provenance | **VERIFIED OFFLINE** (`expand_candidate`, test cha–con, nguồn, hash; 58 test retrieval/review/Phase 2 xanh); trên dữ liệu thật **cần live** |
| Context tới Risk Selection | **VERIFIED OFFLINE** (fake): `references_passed_to_selection ≥ 1` |
| Source-Checked không thành ValidatedEvidence | **VERIFIED OFFLINE** (test Phase 2 + runner đếm riêng `validated_references`/`source_checked_references`) |
| Không kết luận pháp lý khi thiếu evidence | **VERIFIED OFFLINE** (câu cố định `LEGAL_OBSERVATION_TEXT`, `legal_status` chưa xác minh) |
| Context thật có trong DB | **UNVERIFIED** (cần live) |

**6. Ngân sách và an toàn (Tier 2 mặc định = P3-C03 lỗi giả + P3-C05 thật):** Gemini ≤ 15 request (trần cứng 40/lượt), 20.480 token vào / 2.816 ra (cận trên), forecast **0,0118 USD** theo model thực (cap 0,0198; trần mỗi lượt 0,15) — forecast, không phải trần hóa đơn, và runner không cộng dồn nhiều lượt. Supabase: tối đa 7 lời gọi phương thức repository (enforced), ≤ 12 HTTP (cận trên, không đếm trực tiếp), 0 ghi, 0 retry RPC, timeout PostgREST 15 s (client riêng của runner). Mọi request Gemini (kể cả `count_tokens`) qua sổ đếm trước khi gửi; wait quota > 5 s ⇒ ABORTED; `max_retrieval_queries_per_clause=1`, retry và timeout **không đổi**. RPM/TPM của project chưa xác minh (mặc định 15; kế hoạch 15 request vừa một phút).

**7. Tiêu chí cho lượt live Tier 2 (đề xuất, không phải tiêu chí chính thức):**

| Kết quả | Điều kiện |
|---|---|
| **PASS** | case P3-C05 `RETRIEVAL_VERIFIED`: query hợp lệ tới retrieval; Embedding thật thành công; Supabase có truy vấn thật; ≥ 1 context thật qua kiểm nguồn; context **tới** Risk Selection và Selection Gemini thành công; invariants/provenance OK; P3-C03 giữ contract-only; không điều kiện dừng |
| **PARTIAL** | mọi thứ chạy nhưng **0 context** ở mọi case live (corpus rỗng/không khớp, hoặc retrieval trả 0): không tuyên bố RAG thành công |
| **INCONCLUSIVE** | không có query hợp lệ tới retrieval (cổng chủ đề chặn hết, hoặc Query Generator lỗi), hoặc bị dừng (cap, 401/403/429, chờ quota, DB cap) |
| **FAIL** | context lấy được nhưng không tới Selection; invariant/contract-only hỏng; Selection thất bại ở case live; hoặc khẳng định retrieval không khớp trạng thái |

Hai trục báo riêng: `screening_completeness` (điều khoản đặt cọc ở T1a vẫn INCOMPLETE; **Tier 2 không phải bằng chứng đã sửa lỗi này**) và chất lượng risk AI (chỉ đếm; human review PENDING).

**8. Lệnh (PowerShell, từ `backend`; KHÔNG thực thi live ở bước này):**

```powershell
cd E:\project\safenest-ai-limitations\backend
Remove-Item Env:PYTHON_DOTENV_DISABLED -ErrorAction SilentlyContinue
# a) preflight offline (0 request): cần readiness.status = READY_FOR_READ_ONLY_LIVE_ATTEMPT
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 2 --manifest "E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json"
# b) live Tier 2: chỉ sau khi preflight READY VÀ có phê duyệt riêng
$env:GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED = "true"   # chỉ cho phiên PowerShell này (blocker 1)
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 2 --manifest "E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json" --out-dir "$env:LOCALAPPDATA\safenest-phase3" --execute-live-authorized --capture-raw-synthetic
```
Blocker 2 phải được gỡ trong `.env` trước bước (a): bỏ hoặc để trống `GEMINI_EMBEDDING_MODEL_REVISION`. Không chạy lại khi thất bại, không tăng timeout/retry/cap để ép PASS.

**9. Blocker P0 còn lại:** (1) cờ embedding live; (2) `GEMINI_EMBEDDING_MODEL_REVISION` lệch namespace; (3) phê duyệt riêng cho lượt live. Không có blocker code. Chưa biết (chỉ live trả lời): corpus có trong DB, quyền RPC của service role, Gemini có sinh query vượt cổng chủ đề cho P3-C05.

## 7g. Tier 2 lượt 1 — INCONCLUSIVE (2026-11-03): phân tích artifact, offline

Artifact: `phase3_tier2_20261103T094553Z_49a7b254` (ngoài repo). Đối chiếu `ledger.jsonl`, `result.json` (telemetry, `database`, `query_gate`) và hai `report_*.json`. Không gọi API, không đổi `.env`/model/production.

**Điểm dừng chính xác (đã đối chiếu 3 nguồn khớp nhau):** 8/15 request, đúng thứ tự cho mỗi case `legal_query_count_tokens` (thành công, 0,14–0,39 s) → `legal_query_generation` (**HTTP 503 `provider_unavailable`**, 2,8–3,3 s, không retry vì `max_attempts=1`) → `risk_selection_count_tokens` + `risk_selection_generation` (thành công, `gemini-3.5-flash-lite`). Không có query ⇒ không có `retrieve()`, không có `embedding`/`count_tokens` của Embedding, không có RPC `search`/`lexical_search` (`repository_method_calls = {preflight: 1}`). Verdict `INCONCLUSIVE` (`no_usable_queries_for_live_retrieval`) đúng quy tắc: không nêu RAG thành công hay thất bại.

**Phân loại nguyên nhân gốc: lỗi provider HTTP (503) ở Query Generator, VERIFIED; không phải lỗi runner, validator hay cổng nguồn.** Telemetry có HTTP status 503 (khác lượt 2, nơi lỗi không có status); `query_diagnostics`: `group = provider_http`, `category = provider_unavailable`; phản hồi nào cũng không đến được bước parse hay kiểm định danh. **Chưa biết** 503 do tải tạm thời hay do đặc thù model: quan sát tích lũy `gemini-3.1-flash-lite` (Query) 4 lỗi HTTP / 8 lời gọi sinh có kết quả HTTP (lượt 1: 503, 504; lượt 3: 0/3; Tier 2: 503, 503; không tính lượt 2 do lỗi runner), `gemini-3.5-flash-lite` (Selection) 0 lỗi / 8 lời gọi sinh. Mẫu nhỏ, cùng ngày, không kiểm soát tải: gợi ý chứ không kết luận.

**Supabase preflight đã thành công đến đâu:** hai bước chỉ-đọc đã hoàn tất trước khi chạy pipeline (`execute_live` dừng nếu sai): (1) RPC `legal_rag_storage_info` trả đúng `storage_version = legal-rag-storage-v1`; (2) SELECT hàng `legal_rag_namespaces` cho `namespace_id` đã duyệt trả **đúng một hàng có payload bằng với namespace trong manifest**. VERIFIED LIVE: project development truy cập được bằng khóa service role, lược đồ lưu trữ đúng phiên bản, hàng namespace tồn tại và khớp manifest; ghi = 0. **KHÔNG suy ra corpus có dữ liệu:** hàng namespace không phải bảng chunk/tài liệu/context; hai RPC tìm kiếm và `load_evidence` chưa từng được gọi. Trạng thái corpus: `DATABASE_CORPUS_UNVERIFIED` (MANIFEST_VERIFIED_OFFLINE + NAMESPACE_ROW_VERIFIED_LIVE). Việc lượt này vượt qua `verify_embedding_settings` và `require_live_configuration` cho thấy hai blocker cấu hình ở 7f đã được gỡ.

**Báo cáo case:** cả hai case `GEMINI_VERIFIED` (Selection 2/2, mỗi case 1 risk AI hợp lệ, không item bị loại), `screening_completeness = COMPLETE` 2/2, invariants OK, `retrieval_verification = NOT_RUN`. P3-C03 (lỗi retrieval giả) vẫn **chưa được thực thi** vì Query Generator không cho query: nó chưa chứng minh gì về contract-only khi retrieval lỗi ở lượt live. `COMPLETE` ở đây không nói gì về chất lượng risk (human review PENDING).

**Lỗi báo cáo của runner tìm thấy khi đối chiếu (đã sửa, không đổi verdict):** `query_gate.retrieval_attempts` của case P3-C03 là `false` thay vì số: biến `attempted` bị ghi đè bằng biến boolean trong khối kiểm contract-only. Đã đổi tên biến; test chặn tái diễn (đỏ với mã cũ).

**Chuyển riêng `GEMINI_LEGAL_QUERY_MODEL` sang `gemini-3.5-flash-lite` cho một lượt thử — đánh giá khả năng (offline):**

| Khía cạnh | Kết quả | Mức bằng chứng |
|---|---|---|
| Mã Query Generator | đã xử lý riêng model này: `temperature=None` (3.1 dùng `0`); cùng `response_mime_type=application/json`, cùng JSON schema (`_Candidate`), `max_output_tokens=384`, `max_input_tokens=2048`, timeout 30 s | VERIFIED OFFLINE: test dựng request thật bằng SDK giả cho cả hai model, chỉ khác `temperature` |
| Chạy thật với schema Query | **chưa từng** với 3.5 (Selection dùng schema inline khác và chạy 8/8); khả năng 3.5 chấp nhận schema sinh từ Pydantic của Query là hợp lý nhưng **UNVERIFIED** | cần live |
| Giá | `gemini-3.5-flash-lite` 0,30 vào / 2,50 ra đã có trong bảng; preflight `models.status = READY` | VERIFIED OFFLINE |
| Preflight dùng model của môi trường và cập nhật ngân sách | đã chạy preflight với biến môi trường chỉ cho tiến trình (không đụng `.env`; `load_dotenv(override=False)` nên biến phiên PowerShell thắng `.env`) | VERIFIED OFFLINE |
| Runtime/quota | giới hạn RPM/TPM tính **theo model**: khi cả Query và Selection cùng là 3.5 thì chung một bucket (15 RPM mặc định); kế hoạch một case chỉ 9 request Gemini LLM + 4 Embedding (bucket riêng) nên vẫn vừa một phút; quota thật của project chưa xác minh | suy ra từ mã `GeminiRuntime` |
| Token budget | không đổi (2048/384 cho Query) | — |

**Ngân sách cho model mới (forecast, không phải trần hóa đơn; model từ môi trường):**

| Kế hoạch | Request | Token vào/ra (cận trên) | Forecast | Cap chi phí | Cap DB |
|---|---|---|---|---|---|
| Hiện tại, 2 case (Query 3.1) | 15 | 20.480 / 2.816 | 0,0118 USD | 0,0198 | 7 |
| Query = 3.5, 2 case | 15 | 20.480 / 2.816 | 0,0130 USD | 0,0212 | 7 |
| **Đề xuất: Query = 3.5, chỉ P3-C05** | **11** | **12.288 / 1.408** | **0,0070 USD** | **0,0138** | **7** |

**Một kế hoạch live đề xuất (chờ phê duyệt riêng; không chạy ở bước này):** Tier 2, chỉ `P3-C05`, đổi model Query **chỉ cho phiên PowerShell** (không sửa `.env`), bật cờ embedding, `--capture-raw-synthetic` để thấy query Gemini sinh và nhóm cổng chặn nếu có. Lý do chỉ một case: mục tiêu duy nhất là chứng minh P3-C05 tới Supabase retrieval; P3-C03 là đối chứng đã được phủ bằng test offline và có thể chạy riêng sau.

```powershell
cd E:\project\safenest-ai-limitations\backend
Remove-Item Env:PYTHON_DOTENV_DISABLED -ErrorAction SilentlyContinue
$env:GEMINI_LEGAL_QUERY_MODEL = "gemini-3.5-flash-lite"            # chỉ phiên này; .env không đổi
$env:GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED = "true"
$M = "E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json"
# preflight (0 request): cần models.query = gemini-3.5-flash-lite, plan.requests = 11, readiness = READY_FOR_READ_ONLY_LIVE_ATTEMPT
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 2 --cases P3-C05 --manifest $M
# live: chỉ sau preflight READY và phê duyệt riêng
.\.venv\Scripts\python.exe -m scripts.phase3_live --tier 2 --cases P3-C05 --manifest $M --out-dir "$env:LOCALAPPDATA\safenest-phase3" --execute-live-authorized --capture-raw-synthetic
```
Không chạy lại khi thất bại; không tăng timeout, retry, cap request hay cap query (`max_attempts=1`, `max_retrieval_queries_per_clause=1` giữ nguyên).

**Rủi ro còn lại trước lượt live tiếp theo:**
1. **503 có thể lặp lại** với 3.5 (không có retry, `max_attempts=1`): kết quả sẽ lại là INCONCLUSIVE. Không tăng retry trừ khi được duyệt riêng.
2. **Cổng chủ đề** có thể chặn mọi query của P3-C05 nếu Gemini chỉ gợi ý `deposit` mà query nêu `compensation` (điều khoản chứa cả hai cụm): INCONCLUSIVE; `--capture-raw-synthetic` và `query_gate` sẽ cho thấy.
3. **Schema Query chưa từng chạy với 3.5** (UNVERIFIED): có thể bị từ chối hoặc trả JSON khác; kết quả sẽ hiện ở `query_diagnostics`.
4. **Corpus** có thể rỗng/không khớp: retrieval trả 0 context ⇒ PARTIAL, không tuyên bố RAG thành công; quyền các RPC `search`/`lexical_search` cho service role chưa kiểm.
5. Quota thật (RPM/TPM) của project chưa xác minh; forecast không phải trần hóa đơn.
6. Một lượt không chứng minh độ ổn định; human review PENDING; điều khoản đặt cọc ở T1a vẫn INCOMPLETE và Tier 2 không phải bằng chứng đã sửa lỗi này.

## 7h. Tier 2 lượt 2 (PASS API smoke) — chẩn đoán chất lượng RAG, offline (2026-11-03)

**Tier 2 đã PASS ở phạm vi API smoke test. Điều đó KHÔNG có nghĩa RAG cho kết quả đúng, đủ hay áp dụng được; hiệu lực và phạm vi áp dụng của nguồn chưa được xác minh; human review PENDING.** Không có kết luận pháp lý nào trong mục này; mọi nhận xét về phạm vi chỉ dựa trên chính chữ trong đoạn trích và cần người có chuyên môn xác nhận.

Artifact: `phase3_tier2_20261103T135427Z_6a7c18cc` (lượt mới nhất; lượt `…094553Z_49a7b254` là INCONCLUSIVE, giữ nguyên). Có `--capture-raw-synthetic`. Phân tích bằng cách đọc artifact, replay hàm production trên report đã lưu và một thí nghiệm giả; không gọi API.

### Sự kiện live đã quan sát
6/11 request (ledger khớp telemetry): `legal_query_count_tokens` → `legal_query_generation` (1,7 s) → `count_tokens` + `embedding` (0,7 s + 0,8 s) → `risk_selection_count_tokens` → `risk_selection_generation` (1,25 s). Supabase: `preflight` 1, `search` 1, `lexical_search` 1, `load_evidence` 1 phương thức repository (4 ≤ trần 7) + 1 SELECT hàng namespace; ghi = 0. 10,05 s; chi phí quan sát ≈ 0,0011 USD (dự báo 0,0062; forecast, không phải trần hóa đơn). Query thô: `legal_issues = [deposit, compensation]`, 3 query, `identifier_groups` rỗng — query đầu chứa "theo pháp luật Việt Nam" và **không** bị chặn bởi kiểm định danh, tức bản sửa `_REFERENCE` đã được xác nhận live ở trường hợp này.

### A. Các con số và ý nghĩa
| Số | Ý nghĩa (đối chiếu mã) | Bất thường? |
|---|---|---|
| **40** `retrieved_candidate_count` | độ dài danh sách sau hợp nhất dense + lexical (RRF); bằng đúng `POOL_SIZE = 40` mỗi nhánh. Artifact không lưu số lượng từng nhánh nên không biết hai nhánh trùng nhau hay chỉ một nhánh đầy | không có dấu hiệu lỗi; chi tiết từng nhánh UNVERIFIED |
| **5** `expanded_candidate_count` = `source_checked_context_count` | 5 candidate đứng đầu theo RRF (`MAX_EXPANDED_PER_QUERY = 5`) được mở rộng; cả 5 qua `validate_reference_context` (Source-Checked) | đúng thiết kế |
| **0** `validated_evidence_count` | không context nào đủ điều kiện `ValidatedEvidence`. `context_block_reason_counts` chỉ có 3 mã review trên tối đa 1 context (`REVIEW_REQUIRED`, `REVIEW:UNKNOWN_CONTEXT_REVIEW`, `CONTEXT_REVIEW:UNKNOWN_CONTEXT_REVIEW`; những mã này không cấp quyền trích dẫn nhưng vẫn cho phép Source-Checked). Cơ chế chung: `ValidatedEvidence` đòi `independent_citation_eligible`, không `requires_parent_expansion`, không cờ review; chunk có context cha (phần lớn điều luật) không tự đủ điều kiện. Quyết định chi tiết của 5 chunk này không có trong artifact | **đúng thiết kế, nhưng nghĩa là đường pháp lý thực tế chỉ có Source-Checked** (khớp lần live Điều 6 trước đó: 0/80) |
| **2** `references_passed_to_selection` | `_rank_reasoning_references` chọn tối đa 2 excerpt (≤ 2.000 ký tự, bỏ tiêu đề cấu trúc, cần ≥ 2 từ trùng và ≥ 20% từ của query) | xem B |
| **24** `reference_contexts` | **trần cứng 24** của `_reference_contexts` (`[:24]`), áp **trước khi xếp hạng** và trước khi vào report. Mỗi context mở rộng thành toàn bộ ngữ cảnh sinh (đường tiêu đề + các đoạn): chunk 1 có 7 đoạn, chunk 2 có 17 đoạn, 7 + 17 = 24 | **bất thường: cắt cụt âm thầm (QUALITY CONCERN)** |

**Không có trùng lặp:** 24 span khác nhau, 24 nội dung khác nhau, 2 cặp (document, hash, scope), một namespace `57c0396b…`. Bất thường là **cắt cụt, không phải trùng**: 5 context nhưng chỉ 2 `chunk_id` xuất hiện, tức 3 context (hạng 3–5 theo RRF) bị bỏ **trước khi xếp hạng** và không để lại cờ (cờ `MVP_REFERENCE_BUDGET_EXCEEDED` chỉ áp cho `legal_references`, không cho `reference_contexts`). Thí nghiệm giả với 5 context gồm 7/17/6/5/4 đoạn (39 đoạn) cho đúng kết quả: 24 đoạn, chỉ 2 chunk còn lại. Đoạn cuối của chunk 2 kết thúc bằng dấu `;` (một danh sách quyền còn tiếp), nên chunk 2 cũng có khả năng bị cắt giữa chừng. Danh tính của 3 context bị bỏ: **UNVERIFIED** (không nằm trong artifact).

### Nội dung các đoạn nhìn thấy (theo artifact)
| Nguồn (`document_id`; tên văn bản không có trong DTO, hạn chế D-12) | Đoạn | Nhận xét |
|---|---|---|
| `91/2015/QH13`, chunk `3d634d0a…` (7 đoạn) | 5 tiêu đề cấu trúc ("Phần thứ ba", "Chương XV", "Mục 3 …", "Tiểu mục 4. ĐẶT CỌC, KÝ CƯỢC, KÝ QUỸ", "Điều 329. Ký cược") + khoản 1–2 của Điều 329 | nội dung quy phạm chỉ là **Điều 329 "Ký cược"**; khoản 1 nêu "bên thuê tài sản **là động sản** giao cho bên cho thuê … khoản tiền …". **Không có đoạn nào của điều khoản về "đặt cọc"** trong 24 đoạn nhìn thấy |
| `29/2023/QH15`, chunk `439bc99f…` (17 đoạn) | 3 tiêu đề ("Chương II", "KINH DOANH NHÀ Ở, CÔNG TRÌNH XÂY DỰNG CÓ SẴN", tiêu đề Điều 18) + mục 1 (quyền của bên **bán, cho thuê mua**) và mục 2 (quyền của bên **cho thuê** nhà ở…) | các đoạn có liên quan từ vựng: "d) Yêu cầu bên thuê bồi thường thiệt hại hoặc sửa chữa phần hư hỏng do lỗi của bên thuê gây ra" |

Tóm tắt 24 đoạn: 8 đoạn là tiêu đề cấu trúc (33%), trong đó bộ nhận diện `_is_structural_reference_excerpt` chỉ bắt 6 (không bắt "Tiểu mục …" và tiêu đề viết hoa không có "Chương/Mục/Phần/Điều"); 16 đoạn có nội dung.
- **Ký cược động sản bị xem như căn cứ cho đặt cọc thuê nhà? — NEEDS HUMAN REVIEW / QUALITY CONCERN.** Hệ thống không gắn nó là "căn cứ": đoạn nằm trong `reference_contexts` với nhãn "chưa xác minh hiệu lực và phạm vi áp dụng" và **không** được chuyển vào Risk Selection (bị loại bởi ngưỡng trùng từ vựng). Nhưng nó đứng trong danh sách tham khảo của điều khoản đặt cọc phòng, và chữ của nó giới hạn ở "tài sản là động sản". Đây là rủi ro hiển thị cho Phase 4 chứ không phải kết luận pháp lý.
- Phạm vi áp dụng của văn bản `29/2023/QH15` (nhóm "kinh doanh nhà ở") đối với thuê phòng trọ của chủ nhà cá nhân: **UNVERIFIED, NEEDS HUMAN REVIEW**.
- Provenance: `chunk_id`, `document_id`, `source_sha256`, `scope_id=main`, `namespace_id`, `source_span` có ở mọi đoạn và nhất quán trong từng chunk; mối quan hệ cha–con **không** lộ trong DTO nên không kiểm được từ artifact (đã kiểm offline bằng test `expand_candidate`).

### B. Risk Selection
- **Hai tham chiếu thực sự tới Gemini** (replay `_rank_reasoning_references` trên 24 đoạn đã lưu với query được nhận): `ref[15]` "đ) Yêu cầu **bên mua, thuê mua** bồi thường thiệt hại hoặc sửa chữa phần hư hỏng do lỗi của bên mua, thuê mua gây ra;" và `ref[21]` "d) Yêu cầu **bên thuê** bồi thường thiệt hại hoặc sửa chữa phần hư hỏng do lỗi của bên thuê gây ra;". Cả hai chung điểm số (4 từ trùng, 36%).
- **Lý do `REFERENCE_CONTEXT_UNUSED`:** cờ được đặt khi `references_sent > 0` và không có `legal_note` hợp lệ (`mvp_contract_review._finalize_clause`). Đúng ở đây: 2 tham chiếu gửi, `legal_notes = []`.
- **Vì sao Gemini không tạo `legal_notes`:** phản hồi thô cho thấy `legal_notes: []` chủ ý. Prompt nói chỉ trích nguyên văn đoạn tham khảo và "không bắt buộc"; validator hiện không loại gì ở đây (`notes_rejected = 0`). Nên đây **không phải lỗi**: ghi nhận là lựa chọn của mô hình. Hai đoạn gửi đi cũng có lý do để không dùng: `ref[15]` nói về quyền của **bên bán/cho thuê mua** (khác bên) và cả hai là **mục con bị tách khỏi câu dẫn** ("2. Bên cho thuê … có các quyền sau đây:" nằm ở đoạn khác), nên đoạn trích tự nó không nêu chủ thể có quyền. Không suy đoán thêm về lý do của mô hình.
- AI risk: 1 (`deposit/deposit_terms`), quote nguyên văn dài 96 ký tự, được nhận; 1 risk từ khóa; không item bị loại; `screening_completeness = COMPLETE`. `COMPLETE` chỉ là độ phủ kỹ thuật, không nói về chất lượng rủi ro (human review PENDING). Điều khoản đặt cọc của T1a **vẫn** INCOMPLETE và lượt này không chứng minh đã sửa lỗi đó (khác điều khoản, khác lần chạy).
- Source-Checked không bị nâng thành `ValidatedEvidence` (`validated_references = 0`, `source_checked_references = 24`), và không có `legal_observations`.

### C. Cổng query
Replay cổng production (`_bind_legacy_query`) trên 3 query của Gemini (thẻ nguồn `[deposit, compensation]`):
| Query | Kết quả | Lý do |
|---|---|---|
| "Điều kiện hoàn trả tiền đặt cọc khi **chấm dứt hợp đồng** thuê nhà theo pháp luật Việt Nam" | `source_blocked` | nêu chủ đề `termination` (mẫu "chấm dứt"), điều khoản chỉ nói "khi hợp đồng **kết thúc**" và không chứa neo của `termination` |
| "Quy định về việc khấu trừ tiền đặt cọc để bồi thường thiệt hại trong hợp đồng thuê nhà" | **được nhận**, tới `retrieve()` | `deposit` + `compensation` đều có trong nguyên văn |
| "**Nghĩa vụ** hoàn trả tiền đặt cọc **của bên cho thuê** khi kết thúc hợp đồng thuê" | `source_blocked` | khớp mẫu `landlord_obligation`; neo của nó ("bên cho thuê phải", "nghĩa vụ chủ nhà") không có trong nguyên văn, dù điều khoản nói chính việc "Bên cho thuê hoàn trả …" |

- **Dương tính giả về ngữ nghĩa?** Có thể: cả hai query bị chặn là diễn đạt trung thành với nội dung điều khoản (kết thúc ≈ chấm dứt; hoàn trả cọc là nghĩa vụ của bên cho thuê), nhưng cổng là **kiểm từ vựng chủ đề**, cố ý bảo thủ, và đã hoạt động đúng thiết kế. Cộng với T1a lượt 3: 6/12 query bị chặn trong hai lượt live (4 + 2). Đây là bằng chứng về **mất recall**, chưa phải về lỗi.
- **`max_retrieval_queries_per_clause = 1` có bỏ query tốt hơn không?** Ở lượt này **không**: chỉ 1 query đủ điều kiện nên trần không bị chạm (`budget_blocked = 0`). Query bị chặn thật là nguyên nhân bỏ lỡ, không phải trần. Query nào truy xuất tốt hơn: UNVERIFIED (không thể gọi).
- **Không đề xuất nới cổng hay tăng budget**; chỉ đề xuất thu thập thêm bằng chứng (cải tiến 3).

### D. Phân loại
| Hạng mục | Phân loại | Bằng chứng |
|---|---|---|
| Query Generation (3.5, schema Query với 3.5) | VERIFIED LIVE | 1 lần, 3 query hợp lệ, JSON parse OK; một mẫu |
| Bản sửa `_REFERENCE` | VERIFIED LIVE (1 trường hợp) | "pháp luật Việt Nam" không bị chặn; offline 12/12 + 15/15 |
| Embedding thật, Supabase `search`/`lexical_search`/`load_evidence` chạy thật, namespace, ghi = 0 | VERIFIED LIVE | telemetry + `database` |
| Corpus có dữ liệu cho truy vấn này | VERIFIED LIVE (có chunk, 40 candidate) | nhưng đủ/đúng: UNVERIFIED |
| Retrieval → Source-Checked → Selection (2 đoạn) | VERIFIED LIVE | `references_passed_to_selection = 2`; `RETRIEVAL_VERIFIED` |
| Source-Checked ≠ ValidatedEvidence | VERIFIED LIVE + OFFLINE | 0 validated, 24 source-checked; test |
| Risk Selection (Gemini 3.5) | VERIFIED LIVE | 1 item hợp lệ, không bị loại |
| Cắt cụt 24 đoạn trước khi xếp hạng | QUALITY CONCERN | mã + thí nghiệm giả + 7 + 17 = 24 + đoạn cuối kết thúc bằng `;` |
| Đoạn danh sách bị tách khỏi câu dẫn/chủ thể | QUALITY CONCERN | `ref[15]`, `ref[21]` |
| Tiêu đề cấu trúc (8/24) lẫn trong tài liệu tham khảo | QUALITY CONCERN | 6 bắt được, 2 lọt |
| Điều ký cược động sản trong danh sách tham khảo của điều khoản đặt cọc | QUALITY CONCERN / NEEDS HUMAN REVIEW | chữ "tài sản là động sản"; đoạn về đặt cọc vắng trong 24 đoạn thấy |
| Hiệu lực pháp lý; phạm vi áp dụng của hai văn bản; đúng/đủ của nguồn | UNVERIFIED / NEEDS HUMAN REVIEW | không xác minh; `legal_status` chưa xác minh trên mọi đoạn |
| Danh tính 3 context bị bỏ; số lượng theo từng nhánh | UNVERIFIED | không có trong artifact |
| Cổng query chặn 2/3 (6/12 qua hai lượt) | QUALITY CONCERN (recall) | replay cổng; chưa có bằng chứng về lợi ích khi nới |
| Chất lượng rủi ro AI, thiếu sót của Selection | NEEDS HUMAN REVIEW | human review PENDING |
| Ổn định | UNVERIFIED | một lượt |

### Đề xuất cải tiến (tối đa 3; chưa triển khai, cần phê duyệt)
**1. P0 — Xếp hạng trước rồi mới cắt; báo khi cắt.**
- *Bằng chứng:* mục A (7 + 17 = 24; 5 context → 2 chunk; chunk 2 cụt giữa danh sách; 3 context hạng 3–5 chưa từng được xem xét).
- *Thay đổi:* trong `_prepare_clause`/`_reference_contexts`, xếp hạng toàn bộ đoạn của cả 5 context (đã có sẵn `_rank_reasoning_references`) trước khi giới hạn; giữ trần 24 cho `reference_contexts` nhưng chọn theo hạng và đảm bảo mỗi context được đại diện; thêm cờ (chuỗi) `MVP_REFERENCE_CONTEXT_TRUNCATED` khi có cắt. Không đổi DTO, không đổi `ValidatedEvidence`.
- *Tác động:* Selection và báo cáo thấy đoạn tốt nhất của cả 5 context thay vì 2 context đầu; không tăng kích thước prompt (vẫn ≤ 2 excerpt).
- *Rủi ro:* đổi thứ tự/nội dung `reference_contexts` mà frontend có thể đang hiển thị; cần xác nhận với đồng đội.
- *Test:* 5 context 7/17/6/5/4 đoạn ⇒ mọi `chunk_id` được xem khi xếp hạng; cờ cắt xuất hiện; kết quả xác định; đoạn tiêu đề không chiếm chỗ đoạn nội dung; không đoạn nào bị nâng thành `ValidatedEvidence`.

**2. P1 — Giữ câu dẫn của đoạn danh sách.**
- *Bằng chứng:* `ref[21]` và `ref[15]` là mục con "d)/đ)" tách khỏi "2./1. Bên … có các quyền sau đây:"; `ref[15]` thuộc bên khác.
- *Thay đổi:* khi đoạn được chọn bắt đầu bằng ký hiệu mục con (`a)`, `d)`, `1.`), ghép câu dẫn đứng ngay trước nó cùng chunk vào excerpt (vẫn ≤ 2.000 ký tự); nếu không tìm được câu dẫn thì không gửi đoạn đó.
- *Tác động:* bảo toàn chủ thể/quyền (đúng nguyên tắc của roadmap) nếu Gemini dùng đoạn làm `legal_note`.
- *Rủi ro:* thay đổi phạm vi quote hợp lệ của `_validate_reference_quote_scope`; excerpt dài hơn.
- *Test:* đoạn mục con luôn kèm câu dẫn; đoạn mồ côi bị loại; quote vẫn phải nguyên văn trong excerpt; bộ test legal-note hiện có vẫn xanh.

**3. P1 — Thu thập bằng chứng về cổng query trước khi quyết định.**
- *Bằng chứng:* 2/3 query bị chặn trong lượt này, 4/9 ở T1a lượt 3 (cả hai trường hợp là diễn đạt trung thành với điều khoản).
- *Thay đổi (runner, không đụng production):* ghi `blocked_topics` của từng query bị chặn vào `query_gate` và liệt kê chúng cho người đọc gán nhãn "trung thành / lệch chủ đề" (human review); chỉ khi có ≥ vài chục query đã gán nhãn mới cân nhắc điều chỉnh heuristic (và khi đó ưu tiên diễn giải đồng nghĩa có kiểm soát, không nới chung).
- *Tác động:* biết recall bị mất bao nhiêu mà không đổi hành vi.
- *Rủi ro:* gần như không (chỉ thêm dữ liệu chẩn đoán).
- *Test:* `query_gate.blocked_topics` có mặt, không chứa văn bản query.

Không có thay đổi mã trong bước này (chỉ phân tích và cập nhật báo cáo). Dừng tại checkpoint trước khi triển khai bất kỳ cải tiến nào.

## 7i. P0 — xếp hạng toàn bộ đoạn Source-Checked trước khi cắt 24 (offline, 2026-11-03)

Triển khai cải tiến P0 của mục 7h. **Chỉ offline**: không gọi Gemini/Supabase, không chạy lại Tier 2, không đổi DTO/schema/DB/validator/chính sách bằng chứng pháp lý/`AI_PIPELINE.md`, không triển khai hai P1.

**1. Nguyên nhân gốc và bằng chứng.** `_reference_contexts` cắt `[:24]` ngay sau khi mở rộng từng truy vấn, tức **trước** `_rank_reasoning_references` và trước báo cáo. Artifact `…135427Z_6a7c18cc`: 5 context được mở rộng nhưng chỉ 2 `chunk_id` hiện ra (7 + 17 = 24); 3 context hạng 3–5 chưa từng được xem xét, không có cờ nào. Thí nghiệm giả với 39 đoạn tái hiện đúng; và mã cũ làm đoạn liên quan nhất của context thứ tư không bao giờ được xếp hạng.

**2. Phân tích tác động (Task 1) — không có blocker:**
- Nơi cắt: `_reference_contexts` (mỗi truy vấn) và `list(unique_checked.values())[:24]` trong `_prepare_clause` (toàn điều khoản). `_rank_reasoning_references` chỉ được gọi một lần ở `_prepare_clause` (và bởi script đọc báo cáo đã lưu `run_saved_rag_reasoning_retest.py`, không đổi).
- Consumer: **không có** consumer trong repo. `grep` `reference_contexts`/`review_flags`/`MvpContractRiskReport` trong `frontend/src` không có kết quả; không endpoint hay worker nào gọi `MvpContractReviewService` (chỉ dịch vụ và script); `docs/api/API_CONTRACT.md` và `AI_INTERFACE_CONTRACT.md` không nhắc đến các trường này; chỉ runner Phase 3 và hai script live cũ đọc số lượng.
- Hợp đồng: `MvpContractRiskItem.reference_contexts` giữ `max_length = 24`; `review_flags` là danh sách chuỗi tự do; không đổi tên hay kiểu trường. **Không phá API.** Thứ tự hiển thị: khi ≤ 24 đoạn, kết quả giống hệt trước (test so sánh theo thứ tự gốc); khi > 24, các đoạn được giữ vẫn hiển thị theo thứ tự gốc. Tích hợp frontend/worker thực tế chưa tồn tại để kiểm (Phase 4).

**3. Thay đổi (Task 2).** Thứ tự mới: **thu thập mọi đoạn Source-Checked (không cắt) → xếp hạng → giữ tối đa 24 → báo nếu bị bỏ**.
- `backend/app/services/mvp_contract_review.py` (đã đổi ≈ +60/−11 dòng): bỏ `[:24]` trong `_reference_contexts`; thêm `_select_reference_contexts` (+ `_reference_identity`, hằng `MAX_REFERENCE_CONTEXTS = 24`); `_prepare_clause` giữ kèm truy vấn dùng để xếp hạng cho từng đoạn, tính `reasoning_references` từ **toàn bộ** đoạn rồi mới chọn 24 đoạn hiển thị.
- Quy tắc chọn khi tổng số đoạn duy nhất > 24 (không đổi giới hạn 24): các đoạn mà mô hình **đã đọc** luôn được giữ; sau đó đoạn có nội dung trước tiêu đề cấu trúc; rồi số từ trùng và độ phủ so với truy vấn của chính đoạn đó (cùng công thức với bộ xếp hạng hiện có); hòa thì theo vị trí gốc (xác định, không ngẫu nhiên). Các đoạn giữ lại trả về **theo thứ tự gốc**. Không yêu cầu mọi chunk đều có mặt.
- Không đụng: `ValidatedEvidence`, `validate_reference_context`, `validate_expanded_evidence`, danh tính/provenance (`namespace_id`, `chunk_id`, `document_id`, `source_sha256`, `scope_id`, span), `legal_status`, văn bản đoạn; không tạo hay sửa trích dẫn. Giới hạn của mô hình (tối đa 2 excerpt, ≤ 2.000 ký tự) và danh sách trình bày được giữ **riêng**; nhưng hai excerpt đã gửi luôn nằm trong danh sách trình bày. Cắt tham chiếu không đổi `screening_completeness` (kiểm bằng test).
- Cờ `MVP_REFERENCE_CONTEXT_TRUNCATED`: bật **khi số đoạn Source-Checked duy nhất của điều khoản (sau khử trùng theo danh tính) lớn hơn 24**; tắt khi ≤ 24 (kể cả đúng 24).

**4. Trước/sau (kịch bản 5 context × 7/17/6/5/4 = 39 đoạn; đoạn liên quan duy nhất ở context thứ tư):**

| | Trước | Sau |
|---|---|---|
| Đoạn được xem xét khi xếp hạng | 24 (chỉ chunk 0, 1) | **39** |
| Đoạn giữ trong báo cáo | 24: chunk-0 ×7, chunk-1 ×17 | 24: chunk-0 ×7, chunk-1 ×16, **chunk-3 ×1 (đoạn liên quan)** |
| Đoạn liên quan có trong báo cáo / gửi cho mô hình | không / không | **có / có** (`sent = [đoạn liên quan]`) |
| Cờ | `REFERENCE_CONTEXT_NOT_RELEVANT`, `REFERENCE_CONTEXT_EXCEEDS_REASONING_BUDGET` (do đoạn liên quan bị bỏ) | `MVP_REFERENCE_CONTEXT_TRUNCATED` |

**5. Kiểm thử (Task 3).** `backend/app/tests/ai/test_reference_ranking.py`, 16 test: 39 đoạn đều được xem xét và đoạn hạng cao ở context sau được giữ và gửi cho mô hình; tối đa 24; không bắt buộc đủ mọi chunk; ≤ 24 thì không cờ và giữ nguyên thứ tự (cả đúng 24 và 25); thứ tự giữ lại là thứ tự gốc; ổn định giữa các lần chạy và hòa theo vị trí; đoạn trùng danh tính chỉ xuất hiện một lần; provenance và `legal_status` trùng khớp nguồn; `ValidatedEvidence` vẫn 0 và số lần gọi `validate_reference_context` bằng số context; mô hình đọc ≤ 2 excerpt ≤ 2.000 ký tự và chúng nằm trong báo cáo (kể cả khi đoạn dài hơn xếp hạng cao hơn); `screening_status` không đổi khi có cắt; hợp đồng DTO không đổi; tiêu đề bị bỏ trước nội dung; trần giữ cho mọi hình dạng. Kết quả: 6 test đỏ trước khi sửa (đúng lý do), 16/16 xanh sau. Kiểm mutation: khôi phục cắt trước xếp hạng (8 test đỏ), bỏ cờ (5), không ghim đoạn đã gửi (2), đảo tie-break (2), không hạ tiêu đề (1) — đều bị bắt.

**6. Kết quả gate:** xem mục 8. Không có regression mới; 3 failed còn lại là legacy có chủ đích.

**7. Chưa VERIFIED:**
- Hiệu quả trên dữ liệu thật: chưa chạy lại Tier 2; chưa biết 3 context bị bỏ ở lượt trước là gì hay liệu đoạn nào trong đó tốt hơn (UNVERIFIED).
- Xếp hạng chỉ dựa trùng từ vựng (cùng heuristic cũ), không phải đánh giá pháp lý hay ngữ nghĩa; chất lượng đoạn được chọn cần human review.
- `_references` (danh sách `ValidatedEvidence`) còn cắt `[:24]` trước xếp hạng theo cùng khuôn: **chưa sửa** vì ngoài phạm vi được duyệt và hiện luôn 0 đoạn; nên xử lý riêng nếu `ValidatedEvidence` từng khác 0.
- Hai P1 (giữ câu dẫn của mục con; ghi `blocked_topics`) **chưa triển khai**; đoạn mục con vẫn bị tách khỏi câu dẫn.
- Hiệu lực pháp lý và phạm vi áp dụng của mọi nguồn: UNVERIFIED; human review PENDING; G5b BLOCKED/DEFERRED.

## 7j. Thiết kế P1 — giữ ngữ cảnh cha của mục con (Context Integrity) — THIẾT KẾ, chưa triển khai

Chỉ phân tích và thiết kế (offline). Không đổi production, DTO, schema, DB, corpus, validator, `AI_PIPELINE.md`; không chạy lại Tier 2; không làm P1 `blocked_topics`. Có một phép replay chỉ-đọc quy tắc đề xuất trên 24 đoạn đã lưu của Tier 2 lượt 2.

### 1. Nguyên nhân gốc
- **Dữ liệu không thiếu.** Mỗi context mở rộng mang `generation_context` do `assemble_context` lắp: **mỗi đoạn là đúng một block nguyên văn** của văn bản (có `document_id`, `source_sha256`, `scope_id`, `source_span` và đã kiểm `canonical_text[start:end] == text`), gồm block của chunk, block tiêu đề tổ tiên và **toàn bộ block của parent context** (điều/khoản chứa nó). Vì vậy câu dẫn "2. Bên cho thuê … có các quyền sau đây:" **có mặt** cùng context với điểm "d) …".
- **Chỗ làm mất ngữ cảnh:** `_rank_reasoning_references` coi **từng block là một excerpt độc lập**, chấm điểm trùng từ vựng rồi lấy 2 block cao nhất. Điểm "d)/đ)" có nhiều từ trùng hơn câu dẫn nên được chọn **một mình**, tách khỏi chủ thể/quyền ở câu dẫn. Báo cáo (`reference_contexts`) vẫn giữ cả câu dẫn (và sau P0 đoạn đã gửi luôn được hiển thị), nhưng **mô hình** chỉ đọc mục con mồ côi.
- **Metadata cấu trúc lúc chạy:** chunk có `article_number`/`clause_number`/`point_label`, `parent_node_id`, `hierarchy_path`; `ParentContext` có `article_node_id`, `source_node_ids`, `source_block_indices`; document lưu `node_index` (`kind`, `parent_id`). **Nhưng `expand_candidate` chỉ giữ lại fragments và activation decision**: ánh xạ block → node (điều/khoản/điểm) không đi tới tầng chọn tham chiếu. Lấy nó cần mở rộng `ContextExpandedCandidate` (mô hình nội bộ) hoặc parser/chunker — không cần cho MVP (xem 3).
- **Điều kiện/ngoại lệ:** `_validate_reference_quote_scope` chỉ giữ qualifier **trong cùng câu của cùng excerpt**. Ngoại lệ ở khoản/điểm khác ("trừ trường hợp quy định tại khoản 3") không được lấy kèm — giới hạn đã biết (tra cứu ngoại lệ là P1 đã hoãn ở Phase 2).
- **Ràng buộc hiện có của đường đọc của mô hình:** tối đa **2** excerpt, mỗi excerpt ≤ 2.000 ký tự (`generate_selection` từ chối nếu hơn); `RiskSelectionNote.reference_index ≤ 1` trong schema truyền tải; `legal_note` phải là chuỗi con nguyên văn của **một** excerpt; `MvpLegalObservation` lưu document/hash/scope, không lưu span.

### 2. So sánh phương án
| Tiêu chí | **A.** Câu dẫn + mục con là **hai excerpt nguyên văn** | **B.** Một **structured context** (câu dẫn + mục con, giữ danh tính từng phần) | **C.** **Không gửi** mục con thiếu ngữ cảnh |
|---|---|---|---|
| Trung thành pháp lý | tốt: mô hình thấy chủ thể/quyền; quote vẫn có thể chỉ lấy mục con (hiển thị cần đặt câu dẫn cạnh) | tốt nhất: quan hệ cha–con tường minh | tốt (không bao giờ gửi đoạn mồ côi) nhưng có thể không gửi gì |
| Provenance | giữ nguyên từng block (đã có `MvpReferenceContext` riêng) | giữ được nếu thiết kế phần (part) có provenance riêng | không đổi |
| Quote validation | **không đổi** (mỗi excerpt nguyên văn) | **phải đổi**: quote phải nằm trọn trong một phần; cấm quote vắt qua ranh giới; cần chỉ số phần | không đổi |
| Ngân sách token | câu dẫn thường 100–300 ký tự; vẫn ≤ 2 excerpt | tương tự A | giảm |
| DTO/schema | **không đổi** | đổi schema truyền tải (`legal_notes` cần chỉ số phần), prompt, có thể thêm trường cho `MvpLegalObservation` | không đổi |
| Độ phức tạp | thấp (một hàm trong `mvp_contract_review.py`) | cao (prompt + schema truyền tải + validator + DTO) | rất thấp |
| Nguy cơ mất recall | trung bình: một cặp chiếm cả 2 chỗ, mất đoạn thứ hai | thấp | cao: văn bản luật thường đặt nội dung chính ở các điểm |

Không dùng phương án nối hai block thành một chuỗi: quote vắt qua chỗ nối sẽ không còn là chuỗi con nguyên văn của nguồn (chỉ liền mạch khi điểm là mục đầu tiên ngay sau câu dẫn).

### 3. Kiến trúc đề xuất cho MVP: **A + C ("ghép cặp hoặc bỏ")**
- Khi một ứng viên được chọn là **mục con** (dòng bắt đầu bằng ký hiệu điểm `a)`, `b)`, …, `đ)`: nhận diện định dạng, không phán đoán ngữ nghĩa), tìm **câu dẫn** trong cùng document/hash/scope: đi lùi theo `block_index`, bỏ qua các điểm anh em; dừng ở block **không phải điểm** đầu tiên. Block đó là câu dẫn **chỉ khi** không phải tiêu đề cấu trúc, kết thúc bằng dấu `:` và ≤ 2.000 ký tự. Nếu không thỏa (gặp tiêu đề, không có `:`, không có block nào) ⇒ mục con bị coi là **mồ côi và không gửi** (C); chọn ứng viên kế tiếp.
- Gửi cặp theo thứ tự `[câu dẫn, mục con]`, mỗi phần là một excerpt nguyên văn với provenance riêng (A). Một cặp tính là một "đơn vị" và chiếm cả hai chỗ; đoạn không phải mục con vẫn là đơn vị một excerpt như hiện nay. Lấy các đơn vị theo hạng cho tới khi đủ 2 excerpt.
- Không đổi: giới hạn 2 excerpt/2.000 ký tự, schema truyền tải, validator legal-note, `ValidatedEvidence`, DTO, prompt. Cả hai phần được ghim trong `reference_contexts` (cơ chế ghim của P0 đã có).
- Replay chỉ-đọc trên 24 đoạn của Tier 2 lượt 2: quy tắc tìm đúng câu dẫn cho cả hai điểm đã gửi (`ref[15]` → `ref[10]` "1. Bên bán, cho thuê mua …"; `ref[21]` → `ref[17]` "2. Bên cho thuê nhà ở …"). **Hạn chế thấy ngay:** hai điểm hòa điểm, thứ tự gốc ưu tiên `ref[15]` nên cặp được gửi sẽ là cặp của **bên bán/cho thuê mua**, không phải bên cho thuê. Thiết kế làm **chủ thể hiện rõ** (mô hình/người đọc có thể từ chối) nhưng **không** làm xếp hạng đúng hơn: xếp hạng vẫn là trùng từ vựng (và các từ "thuê", "nhà", "bên" là stopword).
- **Giới hạn được giữ nguyên, cần duyệt riêng nếu muốn:** cho phép 2 cặp (4 excerpt) đòi đổi chốt `len(references) > 2` và `reference_index ≤ 1` (schema truyền tải + validator) — ngoài phạm vi; chuỗi câu dẫn nhiều tầng (điều → khoản → điểm) chỉ lấy tầng gần nhất; ngoại lệ ở khoản khác vẫn không được lấy kèm.

### 4. Files cần sửa (khi được duyệt)
- `backend/app/services/mvp_contract_review.py`: thêm hàm tìm câu dẫn và đổi `_rank_reasoning_references` (hoặc hàm bọc ngay sau nó) để chọn theo đơn vị; truyền cho nó toàn bộ đoạn Source-Checked của điều khoản (đã có sẵn sau P0). Ước tính 40–60 dòng.
- Test mới `backend/app/tests/ai/test_reference_leadin_pairing.py`.
- **Không sửa:** `legal_retrieval.py`, chunker/parser, `contract_risk_selection.py`, `gemini_legal_reasoning.py` (prompt/schema), `legal_reasoning_mvp.py` (validator), DTO, DB.

### 5. Breaking API/DTO
Không. DTO, schema truyền tải, validator, prompt giữ nguyên. Thay đổi hành vi nội bộ: đoạn thứ hai gửi cho mô hình có thể là câu dẫn thay vì một đoạn độc lập; có thể không gửi gì khi mọi ứng viên là mục con mồ côi (cờ `REFERENCE_CONTEXT_NOT_RELEVANT` hiện có sẽ xuất hiện thường hơn). Không có consumer frontend/API trong repo (xem 7i).

### 6. Regression risks
1. Mất recall: một cặp chiếm cả hai chỗ; mục con mồ côi bị bỏ.
2. Nhận nhầm câu dẫn: block không phải điểm gần nhất kết thúc bằng `:` nhưng thuộc danh sách khác (đã giảm bằng cách dừng ở tiêu đề và ở block không phải điểm đầu tiên).
3. Văn bản định dạng khác (`a.` thay vì `a)`, danh sách gạch đầu dòng, bảng): không nhận diện là mục con ⇒ hành vi như hiện nay.
4. Câu dẫn quá dài (> 2.000 ký tự) ⇒ mục con bị bỏ.
5. Xếp hạng hòa điểm có thể chọn cặp của bên khác (thấy ở replay); không phải lỗi mới nhưng nay hiện rõ hơn.

### 7. Kế hoạch test offline (khi triển khai)
| Tình huống | Kỳ vọng |
|---|---|
| Điều có câu dẫn và nhiều điểm; một điểm xếp hạng cao | gửi `[câu dẫn, điểm]`, đúng câu dẫn của khoản chứa điểm (không lấy câu dẫn khoản khác) |
| Điểm được retrieval nhưng câu dẫn không nằm trong top theo điểm số | vẫn tìm được vì tra trong toàn bộ đoạn của context, không chỉ top-k |
| Điều kiện/ngoại lệ ở câu dẫn | có trong excerpt câu dẫn; quote của legal note vẫn phải giữ qualifier trong cùng câu (validator cũ) |
| Ngoại lệ ở khoản/điểm khác | không lấy kèm; không có khẳng định nào về ngoại lệ; giới hạn được ghi |
| Điểm có nhiều chủ thể | không đổi nội dung điểm; câu dẫn đi kèm |
| Không có câu dẫn / gặp tiêu đề trước / câu dẫn không kết thúc bằng `:` | không gửi điểm; chọn ứng viên kế tiếp; không lỗi |
| Câu dẫn > 2.000 ký tự hoặc tổng vượt ngân sách token | không gửi cặp; cơ chế bỏ tham chiếu khi vượt token (đã có) vẫn hoạt động |
| Đoạn không phải mục con | hành vi giữ nguyên (2 đoạn độc lập) |
| Source-Checked | không thành `ValidatedEvidence`; số lần kiểm nguồn không đổi |
| Provenance | mỗi excerpt giữ đúng `document_id`, hash, scope, span, `legal_status`; không có văn bản ghép |
| Báo cáo | cả câu dẫn và mục con đã gửi có trong `reference_contexts` |
| Legal note quote vắt qua câu dẫn và mục con | bị validator hiện có từ chối (không là chuỗi con của một excerpt) |
| Replay dữ liệu Tier 2 lượt 2 | cặp gửi đi có câu dẫn đúng của điểm được chọn |

### 8. Acceptance criteria
- Không có mục con nào được gửi cho mô hình mà thiếu câu dẫn cùng nguồn đứng trước nó.
- Mọi excerpt gửi đi là một block nguyên văn với provenance đầy đủ; không có văn bản ghép.
- Không đổi DTO, schema truyền tải, validator, prompt, `ValidatedEvidence`, giới hạn 2 excerpt/2.000 ký tự.
- Product suite xanh; chỉ 3 lỗi legacy có chủ đích.
- Ghi rõ hạn chế: tối đa một cặp, một tầng câu dẫn, không lấy ngoại lệ ở khoản khác, xếp hạng vẫn là trùng từ vựng.

### 9. Phương án tối ưu cho MVP
**A + C (ghép cặp hoặc bỏ), chỉ trong `mvp_contract_review.py`.** Lý do: giải quyết đúng lỗi quan sát được (mục con mất chủ thể) mà không đổi hợp đồng, validator hay prompt; độ phức tạp thấp; bảo toàn quote nguyên văn và provenance. **B** để sau MVP nếu cần nhiều cặp hoặc quan hệ cha–con tường minh (đòi đổi schema truyền tải và validator). **Mở rộng lên 2 cặp** (4 excerpt) là quyết định riêng vì đổi chốt ngân sách và schema.

## 7k. P1 — ghép mục con với câu dẫn (A + C) đã triển khai (offline, 2026-11-03)

Triển khai thiết kế 7j (phương án A + C). Chỉ offline; không gọi Gemini/Supabase, không chạy lại Tier 2; không đổi DTO, validator, prompt, schema, DB, corpus, `AI_PIPELINE.md`; không động đến `_references` hay P1 `blocked_topics`; không tăng giới hạn excerpt/token.

**1. Files thay đổi.** `backend/app/services/mvp_contract_review.py` (file production duy nhất; tổng thay đổi của file này so với commit Phase 2, gồm cả P0 ở 7i, là +151/−14 dòng); `backend/app/tests/ai/test_reference_leadin_pairing.py` (mới, 24 test); mục này của báo cáo.

**2. Quy tắc nhận diện và ghép.**
- *Mục con* = excerpt bắt đầu bằng `x)` với `x` thuộc dãy chữ cái liệt kê của tiếng Việt `abcdđeghiklmnopqrstuvxy` (kiểm **định dạng**, không đọc nghĩa). Không phải mục con ⇒ hành vi như cũ (một excerpt).
- *Tìm câu dẫn* trong **toàn bộ** đoạn Source-Checked của cùng context (không chỉ đoạn xếp hạng cao): đi lùi từng block một. Mỗi bước phải là block **ngay trước** (`block_index − 1`, nên không có gì ẩn trong khoảng trống), cùng `namespace_id`/`chunk_id`/`document_id`/`source_sha256`/`scope_id`; mọi mục con đi qua phải đúng chữ cái liền trước (`d` ← `c` ← `b` ← `a`). Block đầu tiên không phải mục con là câu dẫn **chỉ khi** cuộc đi lùi đã tới `a)`, nó không phải tiêu đề (không bắt đầu bằng `#`, không qua bộ nhận diện tiêu đề cấu trúc), kết thúc bằng dấu `:` và ≤ 2.000 ký tự. Ngược lại mục con là **mồ côi**.
- *Gửi:* mục con có câu dẫn ⇒ hai excerpt riêng `[câu dẫn, mục con]`, mỗi cái là một block nguyên văn với provenance riêng, không nối. Mồ côi ⇒ **bỏ** và xét ứng viên kế tiếp theo thứ tự xếp hạng hiện có (fail closed; nếu không còn gì an toàn thì mô hình nhận 0 tham chiếu và báo cáo vẫn đủ phần contract-only). Một cặp chiếm cả 2 chỗ; một đơn vị không vừa chỗ thì bị bỏ qua. Tối đa 2 excerpt, mỗi cái ≤ 2.000 ký tự (không đổi).
- *Ghim trong báo cáo:* cả hai excerpt đã gửi nằm trong `reference_contexts` bằng cơ chế ghim của P0 (kiểm cả khi báo cáo phải cắt 24).
- Tách hàm xếp hạng cũ: `_ranked_reasoning_references` (toàn bộ, tốt nhất trước; cùng công thức) và `_rank_reasoning_references` (2 đầu, giữ nguyên hành vi cho script đọc báo cáo đã lưu). Mã mới: `_point_letter`, `_context_key`, `_find_lead_in`, `_select_reasoning_references`.

**3. Cách tránh ghép nhầm khoản hoặc nhầm chủ thể.** Metadata hiện có (`document_id`, hash, scope, `block_index`) đủ để chứng minh **sự liền kề trong nguồn** nhưng không có ánh xạ block → khoản/điểm. Vì vậy quy tắc chỉ nhận cặp khi mọi block giữa câu dẫn và mục con đều được thấy và đều là mục con kế tiếp của cùng danh sách. Hậu quả của việc đó: một đoạn văn xen giữa ("2. …"), một chữ cái bị thiếu hoặc lặp, một tiêu đề, một khoảng trống block, danh sách không bắt đầu từ `a)`, câu dẫn không kết thúc bằng `:`, câu dẫn dài quá 2.000 ký tự, hoặc câu dẫn khác document/hash/scope/chunk đều ⇒ **không ghép**. Không dùng nội dung để đoán chủ thể. Tôi không gặp tình huống buộc phải báo BLOCKED: metadata hiện có đủ cho quy tắc bảo thủ này.

**4. Trước/sau trên fixture** (điều có tiêu đề, câu dẫn "2. Bên cho thuê nhà ở … có các quyền sau đây:", `a)`–`c)` không liên quan, `d)` liên quan): trước, mô hình nhận `[d)]` mồ côi; sau, nhận `[2. Bên cho thuê …:, d)]`. Mục con không có câu dẫn: trước được gửi, sau **không** được gửi (ứng viên kế tiếp được dùng, hoặc 0 tham chiếu và cờ `REFERENCE_CONTEXT_NOT_RELEVANT`). Hai danh sách hòa điểm của hai chủ thể: mỗi cặp chỉ chứa câu dẫn của chính nó; cặp đứng trước theo thứ tự gốc được chọn, không ưu tiên bên nào (đảo thứ tự thì cặp kia được chọn).

**5. Trước/sau trên artifact Tier 2 lượt 2** (24 đoạn đã lưu, cùng truy vấn được nhận):
| | Gửi cho mô hình |
|---|---|
| Trước | `đ) Yêu cầu bên mua, thuê mua bồi thường …` (block 181) và `d) Yêu cầu bên thuê bồi thường …` (block 187), cả hai mồ côi |
| Sau | `1. Bên bán, cho thuê mua nhà ở … có các quyền sau đây:` (block 176) rồi `đ) Yêu cầu bên mua, thuê mua bồi thường …` (block 181) |
| Sau, khi bỏ câu dẫn của cặp đầu (kiểm fail-closed) | `2. Bên cho thuê nhà ở …:` (block 183) rồi `d) Yêu cầu bên thuê bồi thường …` (block 187): cặp kia được ghép với **chính** câu dẫn của nó |
Cả 12 mục con trong 24 đoạn đều có câu dẫn chứng minh được (block liền kề 175–189), nên quy tắc không làm rơi mục con nào trên dữ liệu thật này.

**Ghi nhận về xếp hạng (Task 2): chỉ ghi nhận, chưa sửa.** Hai mục con hòa điểm (4 từ trùng, 36%); theo thứ tự gốc, mục thuộc **bên bán/cho thuê mua** (`đ)`) đứng trước nên cặp được gửi là cặp của chủ thể ít liên quan tới hợp đồng thuê phòng hơn so với cặp của **bên cho thuê**. Câu dẫn bây giờ làm chủ thể hiện rõ cho mô hình và người đọc, nhưng **xếp hạng không được cải thiện** và tôi không tuyên bố đã sửa relevance. Không có quy tắc nào ưu tiên bên cho thuê.

**6. DTO/API.** Không đổi: không đổi DTO, schema truyền tải, validator, prompt hay `ValidatedEvidence`; không có consumer frontend/API trong repo. Thay đổi hành vi nội bộ: excerpt gửi cho mô hình có thể là câu dẫn; mục con mồ côi không còn được gửi.

**7. Kết quả test.** `test_reference_leadin_pairing.py`: 24 test (đỏ trước khi sửa vì mục con mồ côi vẫn được gửi, xanh sau): câu dẫn đúng; không có câu dẫn; câu dẫn thuộc khoản khác (đoạn văn xen giữa), thiếu chữ cái, danh sách không bắt đầu từ `a)`, khoảng trống block, tiêu đề, không có `:`; câu dẫn khác document/hash/scope (và kiểm trực tiếp ở vòng đi lùi); câu dẫn không thuộc nhóm xếp hạng cao; câu dẫn > 2.000 ký tự; vượt ngân sách token (cơ chế bỏ tham chiếu của reasoner thật hoạt động với một cặp, và mức dịch vụ giữ báo cáo contract-only); hai mục con hòa điểm của hai chủ thể; đoạn không phải mục con giữ nguyên hành vi; `ValidatedEvidence` vẫn 0 và số lần kiểm nguồn không đổi; quote vắt qua ranh giới hai excerpt bị validator hiện có từ chối; provenance nguyên vẹn; cả hai excerpt có trong báo cáo kể cả khi cắt 24; không quá 2 excerpt; replay artifact; kiểm tính chất trên các danh sách kích thước 1–7. Mutation: 7 chốt (không kiểm `:`, danh sách không cần bắt đầu từ `a)`, không kiểm chuỗi chữ cái, không kiểm document/hash/scope, mục con mồ côi vẫn gửi, chưa nối vào luồng, chấp nhận khoảng trống) — 3 chốt đầu không bị bắt nên đã bổ sung test, sau đó cả 7 đều bị bắt.
Gate: xem mục 8 (product suite không có regression mới; 3 lỗi legacy có chủ đích).

**8. Giới hạn chưa giải quyết.**
- Chỉ nhận diện mục con dạng `x)`; danh sách đánh số lồng nhau (`1.` trong `a)`), gạch đầu dòng, bảng, `(i)` không được xử lý ⇒ hành vi như cũ (không ghép, không bỏ).
- Câu dẫn phải kết thúc bằng `:`; câu dẫn kết thúc bằng `;` hay `.` ("như sau.") không được nhận ⇒ mục con bị bỏ (mất recall, theo hướng an toàn).
- Chỉ một tầng câu dẫn và tối đa một cặp; không lấy câu dẫn cấp điều/khoản trên; ngoại lệ ở khoản/điểm khác vẫn không được lấy kèm. Cho 2 cặp cần đổi chốt 2 excerpt và `reference_index ≤ 1` (quyết định riêng).
- Khoảng trống `block_index` trong context làm mục con bị bỏ dù thực tế đúng cấu trúc (bảo thủ).
- Ứng viên `MvpLegalReference` (đường `ValidatedEvidence`, hiện luôn 0) không được ghép hay bỏ: hành vi như cũ; `_references` còn cắt `[:24]` (chưa sửa theo chỉ đạo).
- Hiệu quả trên dữ liệu thật: **chưa chạy lại Tier 2**; chưa biết Gemini có tạo `legal_notes` hữu ích hơn khi nhìn thấy câu dẫn hay không (UNVERIFIED). Hiệu lực pháp lý và phạm vi áp dụng của nguồn: UNVERIFIED; human review PENDING; G5b BLOCKED/DEFERRED.

**9. Có cần đổi xếp hạng trong tương lai không?** Có, như một quyết định riêng: xếp hạng vẫn là trùng từ vựng; các từ như "bên", "thuê", "nhà" làm hai mục con của hai chủ thể hòa điểm. Hướng cần xem xét (không làm bây giờ, không dùng quy tắc cứng ưu tiên bên cho thuê): chấm điểm dựa trên cả câu dẫn (chủ thể) và mục con, hoặc đánh giá liên quan do con người gán nhãn để chọn một cải tiến có bằng chứng. Cần dữ liệu live và human review trước khi quyết định.

## 7l. Tier 2 sau P0/P1 — phân tích nguyên nhân gốc (offline, 2026-11-03)

Artifact: `phase3_tier2_20261103T144130Z_e71dac07` (mới nhất) so với `…135427Z_6a7c18cc` (trước hai bản sửa), có `--capture-raw-synthetic`. Chỉ đọc artifact, replay hàm production trên đúng ngữ liệu và bản nháp thô của mô hình. Không gọi Gemini/Supabase, không sửa production/validator/prompt/DTO/schema, không chạy lại Tier 2. **Không tuyên bố Phase 3 FULL PASS hay AI backend READY.** Hai lượt dùng truy vấn do Gemini sinh khác nhau (truy vấn thứ nhất giống nhau, truy vấn thứ hai và thứ ba khác nhau), nên mọi chênh lệch dưới đây chưa được quy cho P0/P1 trừ khi có bằng chứng.

### Task 1 — vì sao item bị loại (`item_structure_invalid`)
- **Nhánh cụ thể (VERIFIED OFFLINE, replay bằng validator production trên đúng điều khoản và bản nháp thô):** nhánh *focus và related nằm trong cùng đơn vị hiển thị* (`focus_unit in related_units`). Điều khoản có **một** câu thân (đơn vị `(30, 163)`). Bản nháp: `focus_quote = "hoàn trả tiền đặt cọc"` và `related_quotes = ["sau khi trừ các khoản bồi thường thiệt hại do Bên thuê gây ra."]`; **cả hai** đều khớp nguyên văn và duy nhất trong điều khoản (nên kiểm tra quote nguyên văn qua), nhưng cùng nằm trong câu thân, nên cấu trúc item bị từ chối.
- **Phân loại: hành vi của mô hình, không phải regression của pipeline.** Prompt có sẵn quy tắc "related_quotes … chỉ khi điều kiện/phủ định/ngoại lệ nằm ở **câu khác**"; mô hình đưa một điều kiện **cùng câu** vào `related_quotes`. Chênh lệch giữa hai lượt: lượt trước mô hình đặt cả mệnh đề "sau khi trừ …" vào `focus_quote` và để `related_quotes = []` (được nhận); lượt này tách ra. Bằng chứng chống giả thuyết "do P0/P1": file validator và prompt không đổi so với commit Phase 2 (`git diff` rỗng); P0/P1 chỉ chọn tham chiếu, không đụng cấu trúc item; và ở T1a lượt 3 (Tier 1, **không có tham chiếu nào** trong prompt, trước hai bản sửa) điều khoản đặt cọc cũng có `item_structure_invalid` (nguyên nhân khi đó không lưu bản nháp: UNVERIFIED, nhất quán nhưng không chứng minh). Điều không loại trừ được: nội dung tham chiếu trong prompt khác giữa hai lượt và mô hình không đặt nhiệt độ (3.5), nên dao động lấy mẫu và ảnh hưởng của tham chiếu chưa tách được (INCONCLUSIVE).
- **Hai chỉ dẫn trong prompt kéo ngược nhau (QUALITY CONCERN):** "focus_quote: **cụm ngắn nhất** gây lo ngại" khiến mô hình bỏ mệnh đề điều kiện khỏi `focus`, rồi bù bằng cách đưa nó vào `related_quotes`, đúng cái validator cấm khi cùng câu. Replay cho thấy hai dạng thay thế **đều được nhận** bởi validator hiện có: giữ nguyên `focus` và bỏ `related_quotes` (ACCEPTED), hoặc dạng của lượt trước (focus mang mệnh đề điều kiện, ACCEPTED). Báo cáo hiển thị cả câu của đơn vị trong cả hai trường hợp (đơn vị `(30, 163)`), nên điều kiện không mất khỏi bản hiển thị.
- **Có cải thiện được bằng prompt mà không đổi validator không?** Khả năng cao nhưng **UNVERIFIED** (cần lượt live riêng, mẫu nhỏ, mô hình không xác định).
- Thống kê chọn rủi ro live đã quan sát: 10 lời gọi Selection thành công về mặt API (T1a lượt 1 và 3: 3 mỗi lượt; Tier 2 lượt 1: 2; Tier 2 lượt 2 và lượt này: 1 mỗi lượt); 3 lời gọi có item bị loại, đều ở điều khoản đặt cọc (T1a lượt 1, T1a lượt 3, Tier 2 lượt này), trong đó chỉ lượt này có bản nháp để xác minh. Chưa đủ dữ liệu để nói tỷ lệ.

### Task 2 — P1 (ghép câu dẫn) có thật sự hoạt động trong lượt live này không?
- **Không được thực thi, nên không được kiểm chứng live (INCONCLUSIVE).** Replay `_select_reasoning_references` trên 24 đoạn đã lưu và truy vấn được nhận ("Thời hạn bên cho thuê phải hoàn trả tiền đặt cọc …") chọn đúng hai excerpt mà cách chọn cũ cũng chọn: block 2075 của chunk `a09daf94` ("1. Bên thuê phải trả đủ tiền thuê đúng thời hạn …") và block 1485 của chunk `3d634d0a` ("1. Ký cược là việc bên thuê tài sản là động sản …"), cùng `91/2015/QH13`, hash `e2c7cef6…`, scope `main`. Cả hai đều là **khoản đánh số "1."**, không phải mục con `x)`, nên nhánh ghép cặp không chạy (0 mục con trong lựa chọn). Hai excerpt đã gửi nằm trong 24 đoạn hiển thị. Tái hiện này suy ra từ artifact (artifact không ghi trực tiếp excerpt đã gửi); tính đúng đắn dựa trên: các đoạn được chọn luôn được ghim nên có mặt trong 24 đoạn hiển thị, ứng viên bị bỏ không thể tạo ra câu dẫn mới. Chỉ số gián tiếp phù hợp: `reasoning_input_tokens` 834 so với 765 ở lượt trước.
- **Đã kiểm chứng offline** (mục 7k): replay trên artifact lượt 2 cũ ghép đúng câu dẫn cho cả hai mục con; 24 test. Chưa có lượt live nào có mục con được chọn.
- **Context integrity khác semantic relevance:** hai excerpt tự thân đã có chủ thể trong câu ("Bên thuê phải …", "Ký cược là việc bên thuê tài sản là **động sản** …"), tức không bị mất ngữ cảnh cấu trúc; nhưng **độ liên quan ngữ nghĩa là QUALITY CONCERN / NEEDS HUMAN REVIEW**: đoạn thứ nhất nói về nghĩa vụ trả tiền thuê (không phải hoàn cọc), đoạn thứ hai về ký cược động sản. Chúng được chọn do trùng từ vựng ("thời hạn", "bên thuê", "tiền").
- `legal_notes = []`: lựa chọn của mô hình, không phải lỗi (`notes_rejected = 0`, `REFERENCE_CONTEXT_UNUSED`).

### Task 3 — P0 và độ trễ
- **Số chunk khác nhau:** 24 đoạn hiển thị thuộc **2 chunk** (trước) và **5 chunk** (sau: 9 + 2 + 4 + 3 + 6 đoạn, hai văn bản `29/2023/QH15` và `91/2015/QH13`), tức cả 5 context mở rộng đều có đại diện; chỉ 1 chunk (`3d634d0a`) trùng giữa hai lượt. Cờ `MVP_REFERENCE_CONTEXT_TRUNCATED` xuất hiện (**VERIFIED LIVE**: cơ chế báo cắt hoạt động). Trước, 3 context bị bỏ im lặng.
- **Quy cho P0 hay cho truy vấn?** Không tách được (INCONCLUSIVE): hai lượt có truy vấn được nhận khác nhau, nên hai tập 40 candidate/5 context khác nhau, và artifact mới chỉ giữ 24 đoạn đã chọn nên không dựng lại được phản thực tế "mã cũ trên cùng 5 context này". Có thể khẳng định: cơ chế mới *cho phép* đại diện nhiều chunk; không thể khẳng định mã cũ sẽ cho 2 chunk trên truy xuất mới.
- **Độ trễ theo thao tác (ms), lượt trước → lượt này:** sinh truy vấn 1.703 → **12.828**; sinh Selection 1.250 → **23.484**; các thao tác khác tương đương (count truy vấn 281 → 390, count Embedding 734 → 688, embedding 828 → 719, count Selection 265 → 266). Tổng thời gian chạy 10,05 s → 53,06 s.
- **Bằng chứng về nguyên nhân độ trễ:**
  - Sinh truy vấn có cùng số token vào (155) và ra (116/117) ở hai lượt và chạy **trước** mọi mã P0/P1 (không có mã của hai bản sửa trong bước này) ⇒ chậm 7,5 lần ở đây **không thể do P0/P1**: dao động phía nhà cung cấp.
  - Sinh Selection: 834 so với 765 token vào (+9%), 94 so với 90 token ra; không thể giải thích 19 lần chậm hơn bằng kích thước. Hai bản sửa không thêm request nào (6 request ở cả hai lượt) và mã mới chạy ~1,2 ms (chọn tham chiếu) và ~3,7 ms (xếp hạng/cắt 72 đoạn) khi đo offline. Dao động phía nhà cung cấp là giải thích phù hợp nhất nhưng **không chứng minh được** vì prompt Selection khác nhau giữa hai lượt (INCONCLUSIVE).
  - Tổng độ trễ request Gemini trong telemetry: lượt trước 5,1 s, lượt này 38,4 s; phần **ngoài** telemetry Gemini là ~5,0 s và ~14,7 s (gồm Supabase `search`/`lexical_search`/`load_evidence` chưa được đo riêng, ngủ 1 s giữa các request embedding, ghi báo cáo). ~9,7 s tăng thêm nằm ở thao tác không được đo: **nguyên nhân UNVERIFIED** (khoảng trống đo lường, không quy cho P0/P1).

### Phân loại
| Hạng mục | Phân loại |
|---|---|
| Truy vấn → embedding → Supabase search/lexical/load_evidence → Source-Checked → Selection chạy thật lần nữa; ghi = 0 | VERIFIED LIVE |
| Cờ cắt `MVP_REFERENCE_CONTEXT_TRUNCATED`; 5 chunk có đại diện sau P0 | VERIFIED LIVE |
| Nhánh gây `item_structure_invalid` (cùng đơn vị) và hai dạng thay thế được nhận | VERIFIED OFFLINE |
| Item bị loại là hành vi mô hình, không phải regression của P0/P1 | VERIFIED OFFLINE (code không đổi, T1a lượt 3 không có tham chiếu) + INCONCLUSIVE (dao động lấy mẫu chưa tách được) |
| Ghép câu dẫn P1 trong luồng live | INCONCLUSIVE (không được thực thi); VERIFIED OFFLINE trên artifact lượt 2 cũ |
| Hai excerpt đã gửi thuộc đúng danh sách/nguồn, có trong báo cáo | VERIFIED OFFLINE (replay) |
| Độ liên quan của hai excerpt đã gửi; ký cược động sản trong tham chiếu của điều khoản đặt cọc | QUALITY CONCERN / NEEDS HUMAN REVIEW |
| Độ trễ 53 s | INCONCLUSIVE; không do P0/P1 (truy vấn) và chưa chứng minh (Selection, ~9,7 s ngoài telemetry không đo) |
| `screening_completeness` INCOMPLETE ở lượt này | do item bị loại; không phản ánh chất lượng nguồn |
| Chất lượng rủi ro AI, hiệu lực/phạm vi nguồn | NEEDS HUMAN REVIEW (PENDING) |

### Task 4 — tối đa 3 phương án (chưa triển khai; cần phê duyệt riêng)
**1. P0 — làm rõ quy tắc `related_quotes` trong prompt (chỉ prompt, không đổi validator).**
- *Bằng chứng:* bản nháp thô lượt này và replay validator (nhánh `focus_unit in related_units`); hai dạng thay thế được nhận.
- *Root cause:* "cụm ngắn nhất" đẩy điều kiện cùng câu sang `related_quotes`, trái quy tắc chính prompt.
- *Phạm vi:* chuỗi trong `build_selection_prompt` (`gemini_legal_reasoning.py`): nêu rõ rằng cả câu chứa `focus_quote` luôn được hiển thị nên điều kiện cùng câu **không** đưa vào `related_quotes` (để rỗng), và chỉ dùng `related_quotes` cho câu khác; đổi "cụm ngắn nhất" thành "cụm ngắn". Không đổi schema, validator, DTO.
- *Rủi ro:* mô hình bỏ related ở cả trường hợp khác câu hợp lệ; prompt dài thêm ~40–60 token; hành vi mô hình đổi ở các điều khoản khác.
- *Test mục tiêu:* test chuỗi prompt; kiểm thử với SDK giả cho hai dạng phản hồi (được nhận / bị loại) trên điều khoản một câu và nhiều câu; mọi test chọn rủi ro hiện có xanh; đo chênh token.
- *Tiêu chí offline:* không regression; số token prompt tăng ≤ 60; replay hai dạng phản hồi cho kết quả như bảng trên. *Tiêu chí live (riêng):* trên N lượt điều khoản có điều kiện cùng câu, không còn `item_structure_invalid`; chưa hứa trước.

**2. P1 — đo lường để tách nguyên nhân (chỉ runner, không đổi production).**
- *Bằng chứng:* ~9,7 s ngoài telemetry Gemini không giải thích được; mô hình dao động giữa hai lượt.
- *Phạm vi:* `scripts/phase3_live.py`: đo thời gian từng phương thức repository (`search`, `lexical_search`, `load_evidence`) và từng giai đoạn embedding/retrieval; ghi mã nhánh cấu trúc của item bị loại bằng cách chạy lại hàm production (không sao chép quy tắc); ghi excerpt đã gửi (chỉ nhận dạng block, không văn bản) để kiểm chứng P1 trực tiếp.
- *Rủi ro:* gần như không (thêm dữ liệu chẩn đoán). *Test:* thời gian có mặt, không chứa văn bản; test hiện có xanh. *Tiêu chí:* lượt live sau có phân rã độ trễ đủ để quy nguyên nhân.

**3. P1 (cần quyết định riêng về luật xác thực — không khuyến nghị nếu phương án 1 đủ) — bỏ related cùng đơn vị thay vì loại cả item.**
- *Bằng chứng:* bỏ `related_quotes` thì item được nhận và bản hiển thị y hệt (cả đơn vị `(30, 163)`).
- *Phạm vi:* `validate_risk_selection` (đổi luật xác thực): bỏ các related cùng đơn vị với focus; vẫn loại `possible_conflict` không còn related.
- *Rủi ro:* che hành vi sai của mô hình; đổi hợp đồng xác thực; cần phê duyệt riêng.
- *Test mục tiêu:* item thường được nhận khi related cùng đơn vị bị bỏ; `possible_conflict` chỉ còn related cùng đơn vị bị loại; không đổi ghép/trùng; kiểm tra quote nguyên văn vẫn bắt buộc.
- *Tiêu chí:* chỉ được xét nếu phương án 1 không giảm đủ số item bị loại ở lượt live riêng.

**Khuyến nghị:** phương án 1 (prompt) cùng phương án 2 (đo lường) trước; phương án 3 chỉ khi bạn quyết định đổi luật xác thực. Không thực hiện cải tiến nào khi chưa được duyệt riêng.

## 7m. Làm rõ prompt `related_quotes` (P0) và telemetry của runner (P1) (offline, 2026-11-03)

**Phạm vi:** chỉ offline. Không gọi Gemini/Supabase, không chạy lại Tier 2, không đổi validator, schema, DTO, enum, API, Query Source Gate, xếp hạng tham chiếu, ghép câu dẫn, `_references`. Chưa commit.

### Nguyên nhân gốc và phạm vi sửa
Mục 7l: Gemini đưa điều kiện **cùng câu** với `focus_quote` vào `related_quotes`; validator production loại item (`item_structure_invalid`, nhánh `focus_unit in related_units`). Hệ thống luôn hiển thị cả đơn vị câu chứa `focus_quote`, nên điều kiện cùng câu không cần (và không được) nằm trong `related_quotes`. Hai chỉ dẫn cũ kéo ngược nhau: "cụm **ngắn nhất**" khuyến khích mô hình cắt điều kiện khỏi focus rồi bù bằng related. Sửa chỉ ở văn bản chỉ dẫn của `build_selection_prompt`.

### Prompt trước / sau (chỉ đoạn thay đổi)
- **Trước:** `focus_quote: the shortest verbatim phrase that causes concern, from one source segment. related_quotes: verbatim quotes from the same clause, only when a condition, negation or exception that changes the meaning sits in a different sentence.`
- **Sau:** `focus_quote: a short verbatim phrase that states the concern, from one source segment, keeping any condition, negation or exception that changes its meaning. related_quotes: verbatim quotes from the same clause, only for such a condition, negation or exception in a different sentence than focus_quote; the whole sentence containing focus_quote is shown anyway, so for a condition in that same sentence leave related_quotes empty.`
- Không thêm few-shot. Các chỉ dẫn khác (legal_notes, read_only_heading, `items: []`, "character for character") giữ nguyên và được test khóa lại.

### Chênh lệch token
Phương pháp xác định, lặp lại được: phần chỉ dẫn (mọi dòng trước dòng JSON dữ liệu) của prompt dựng bằng `build_selection_prompt` với clause test, ước lượng bằng `unit_cost` của repo (= ceil(số byte UTF-8 / 4)); **không** phải tokenizer của Gemini.

| | ký tự | byte | ước lượng token |
|---|---|---|---|
| Trước | 2376 | 2451 | 613 |
| Sau | 2565 | 2640 | 660 |
| Chênh lệch | +189 | +189 | **+47** (ngân sách ≤ 60) |

Số token thật theo Gemini chưa đo (UNVERIFIED); lượt live kế tiếp có `count_tokens` sẽ cho số thật. Test `test_the_prompt_grew_by_at_most_60_estimated_tokens` khóa ngân sách theo phương pháp trên.

### Files thay đổi
- `backend/app/integrations/ai/gemini_legal_reasoning.py` — chỉ chuỗi chỉ dẫn trong `build_selection_prompt`.
- `backend/scripts/phase3_live.py` — chỉ telemetry (xem dưới).
- Test mới: `backend/app/tests/ai/test_selection_prompt_related_quotes.py` (14), `backend/app/tests/ai/test_phase3_runner_telemetry.py` (21).

### Telemetry mới của runner (không đổi payload, retry, timeout, model, budget, logic PASS/FAIL, số request)
- `ReadOnlyRepository(on_timing=…)`: `elapsed_ms` + `outcome` (ok/error) cho **mỗi phương thức repository thật sự chạy** (preflight, search, lexical_search, load_evidence…); lời gọi bị chặn bởi giới hạn chỉ-đọc/số lần gọi không được tính thời gian; ngoại lệ được ném lại nguyên vẹn.
- `TimedRetrieval`: thời gian hai giai đoạn `retrieve` (embedding + search + lexical + xếp hạng RRF) và `expand` (load_evidence), ủy quyền không đổi.
- Thời gian truy vấn `legal_rag_namespaces` ở Tier 2; `database.timings_ms` theo phương thức (calls, total, max, errors).
- Mỗi case: `latency_breakdown_ms` (Gemini query, Gemini selection, embedding, retrieve, expand, `retrieve_other_ms`, `expand_non_db_ms`, `residual_ms`, `db_ms`). `residual_ms` = elapsed − (query + selection + retrieve + expand).
- `selection_diagnostics.reference_calls[].references`: `document_id`, `chunk_id`, `block_index`, `kind` (`heading`/`paragraph`/`list_item`/`lead_in`) của từng excerpt thật sự gửi cho mô hình; `p1_pairing` = {triggered, pairs_sent, orphan_points_sent}. Phân loại chỉ theo định dạng (chữ cái `x)`, dấu `:` cuối, tiền tố `#`), không đọc nghĩa. Tier 1 (không có tham chiếu) ghi danh sách rỗng.
- `selection_diagnostics.rejection_branch = "UNAVAILABLE"` khi có item bị loại: validator chỉ lộ mã ổn định (`rejection_codes`), không lộ nhánh bên trong; **không sao chép hay sửa validator** để suy ra nhánh.
- Không ghi: nội dung prompt, quote, văn bản hợp đồng/excerpt, query, khóa/token (test kiểm chuỗi cấm trên toàn bộ kết quả phiên).
- Điểm đo bị bỏ: thời gian xếp hạng/chọn tham chiếu cục bộ nằm **bên trong** service production, không có điểm đo an toàn mà không sửa service → ghi `UNAVAILABLE` (số offline: mục 7k, ~1,2 ms và ~3,7 ms).
- Telemetry bọc `try/except` (`_safely`): một diagnostic lỗi không làm hỏng pipeline (có test).

### Kiểm thử (offline, SDK/repository giả)
- Prompt (14): chỉ dẫn tách cùng-câu/khác-câu, còn bảo vệ điều kiện/ngoại lệ/phủ định, các chỉ dẫn khác không đổi, ngân sách token; validator production (không đổi) vẫn chấp nhận related rỗng khi điều kiện cùng câu, vẫn loại related cùng câu, vẫn nhận related ở câu khác, `possible_conflict` vẫn cần related ở câu khác, focus bị sửa/nối vẫn bị loại, quote vẫn phải nguyên văn và duy nhất; kết quả qua service với reasoner giả. Các test chỉ dẫn **thất bại trước khi sửa prompt** (RED quan sát: 2 test), các test validator vốn đã mô tả hành vi hiện có nên xanh ngay (chúng khóa hành vi, không chứng minh thay đổi).
- Telemetry (21): có thời gian khi phương thức được gọi, không có thời gian giả cho phương thức không gọi; lỗi/timeout truyền nguyên và phân loại đúng (`RETRIEVAL_SERVICE_UNAVAILABLE`, `RETRIEVAL_DATA_INVALID`, `TimeoutError` không được chứa → ABORTED như cũ); kết quả retrieval và số request/verdict giống nhau có/không có thời gian; identity khớp references truyền vào mô hình; pairing có/không kích hoạt; giới hạn chỉ-đọc và số lần gọi không đổi; không rò văn bản/khóa.
- **Mutation:** 17 mutant của telemetry (tắt thời gian, sai phương thức, lỗi ghi thành ok, nuốt ngoại lệ, đổi kết quả retrieval, diagnostic lỗi không được chứa, sai block_index, không đếm pair/orphan, rò excerpt, bỏ `lead_in`, đoán nhánh từ chối, pairing luôn bật, residual bỏ selection, sai stage DB, không đưa breakdown vào kết quả) — **17/17 bị bắt**, file được khôi phục và so sánh. Prompt: không chạy mutation riêng; bằng chứng là RED ở trên.

### Quality gate
Product suite (bỏ file legacy): **1566 passed, 20 skipped, 0 failed** (baseline 1531; +35 = 14 + 21). Legacy: `3 failed, 7 passed` (đã biết, không sửa). Toàn bộ: `3 failed, 1573 passed, 20 skipped`. Ruff, `pip check`, `git diff --check`: PASS.

### Còn UNVERIFIED
- **Gemini có tuân theo chỉ dẫn mới hay không** — chưa có lượt live nào sau thay đổi. Chỉ chỉ dẫn được kiểm thử offline.
- Số token thật của prompt mới (chỉ có ước lượng).
- Độ trễ 53 s: telemetry mới sẽ cho thấy phần Supabase/embedding/ngoài-Gemini, nhưng chưa có số liệu.
- P1 trong luồng live (cần lượt có mục con được chọn); chất lượng ngữ nghĩa của excerpt; hiệu lực pháp lý — NEEDS HUMAN REVIEW.

### Rủi ro của prompt mới
- **Recall của `related_quotes` có thể giảm:** mô hình có thể bỏ related cả ở trường hợp điều kiện nằm ở câu khác hợp lệ → mất ngữ cảnh trong risk. Với `possible_conflict` (bắt buộc có related ở câu khác) có thể gây loại item nếu mô hình bỏ related.
- `focus_quote` có thể dài hơn ("giữ điều kiện") → vẫn phải nguyên văn, từ một segment; vượt segment sẽ bị validator loại như cũ.
- Mô hình vẫn có thể đưa điều kiện cùng câu vào related (chỉ dẫn không phải bảo đảm); khi đó item vẫn bị loại, fallback keyword giữ nguyên.

### Kế hoạch đánh giá live riêng (CHƯA thực thi, cần phê duyệt riêng)
Lặp lại Tier 2 (P3-C05) cùng ngưỡng ngân sách, bật telemetry mới; đo trên **nhiều lượt** (≥ 3) vì sai khác lấy mẫu chưa tách được: (1) tỷ lệ item bị loại `item_structure_invalid` và `related_quotes` rỗng/không rỗng; (2) có `possible_conflict` bị loại do thiếu related không; (3) `latency_breakdown_ms` để định vị phần ~9,7 s ngoài Gemini; (4) `p1_pairing` có kích hoạt không; (5) số token thật. Tiêu chí chỉ có ý nghĩa là phát hiện hồi quy hoặc cải thiện **so với 1 mẫu** — không đủ để kết luận thống kê.

## 7n. Retrieval Error Attribution — Điều 328 BLDS 2015 (offline, 2026-11-03)

**Phạm vi:** chỉ offline, chỉ đọc. Không gọi Gemini/Supabase, không re-embed/re-ingest, không sửa production/DB/schema/DTO/validator/prompt/ranking, không chạy lại Tier 2, chưa commit. Điều 328 được coi là **ứng viên kỳ vọng liên quan (giả thuyết cần nhãn của người có chuyên môn pháp lý)**, chưa phải nhãn đã duyệt.

### Nguồn bằng chứng và phương pháp
1. Bốn artifact Tier 2 dưới `AppData\Local\safenest-phase3\` (lượt mới nhất `…T151439Z_d284ba59`, có telemetry mục 7m).
2. Repo cũ, **chỉ đọc** (`E:\project\safenest-ai\backend\`): `.tmp-legal-ingestion/full-run-manifest.json` (`mode: DRY_RUN`, hash `5010c311…`), corpus nguồn `data/legal-corpus/source/01_BLDS_2015.md`, các log ingestion `.tmp-legal-ingestion/*.jsonl`, `embedding-cache.sqlite3` (mở `mode=ro&immutable=1`).
3. **Dựng lại kế hoạch ingestion offline** bằng chính `prepare_ingestion_plan` của repo này trên corpus nguồn (không mạng): `namespace_id` trùng manifest (`57c0396b…`), **5548/5548 `chunk_id` và 5548/5548 `embedding_text_sha256` trùng manifest**. Nhờ đó văn bản chunk, input embedding và generation context của mọi chunk là **VERIFIED OFFLINE** (suy ra bằng mã production, không phải đọc từ DB).
4. Lưu ý: `source_spans` trong manifest là offset trên văn bản chuẩn hóa của parser (LF), không phải trên file thô (CRLF); mọi đoạn trích dưới đây lấy từ parser production, không cắt file thô.

### A. Lượt live mới nhất (T151439Z) — bằng chứng VERIFIED LIVE
- Verdict `PASS`, scope `API_SMOKE_TEST_ONLY`; `retrieval_verification = VERIFIED`; `screening_completeness = COMPLETE`; 1 AI risk được nhận, `items_rejected = 0`, `rejection_codes = {}`; `p1_pairing = {triggered: true, pairs_sent: 1, orphan_points_sent: 0}` (cặp `lead_in` block 176 + `list_item` block 181, cùng chunk `439bc99f`, văn bản `29/2023/QH15`).
- **Một mẫu:** prompt mới cho kết quả hợp lệ ở lượt này; chưa suy ra được tỷ lệ (UNVERIFIED).
- Độ trễ (63,84 s) nay có phân rã: Gemini query 17,0 s; Gemini selection 16,3 s; embedding (`count_tokens` + embed) 22,4 s; giai đoạn `retrieve` 29,2 s = embedding 22,4 s + RPC `search` 6,56 s + RPC `lexical_search` 0,24 s + ≈0,01 s; `expand` 1,33 s (`load_evidence` 1,30 s); `residual` 0,03 s. Khoảng ~9,7 s "ngoài Gemini" của mục 7l, ở lượt này, chủ yếu là embedding truy vấn (nằm trong telemetry request, không phải DB) và RPC `search`. Ngoài case: preflight 1,83 s, truy vấn namespace 0,24 s. Một mẫu — chưa kết luận về độ biến thiên.

### B. Điều 328 theo từng tầng (nguồn → Supabase)
| Tầng | Kết quả | Phân loại |
|---|---|---|
| File nguồn | Có `### Điều 328. Đặt cọc` (khoản 1, 2) trong `01_BLDS_2015.md`; SHA-256 file `e2c7cef6…` = `source_sha256` trong manifest = `source_sha256` của các fragment live | **VERIFIED** (offline) |
| Parse + chunk | Chunk `a1a60731…`: `article`, `article_number=328`, nguyên Điều (tiêu đề + khoản 1 + khoản 2), không bị cắt giữa khoản; phân cấp `Phần thứ ba > Chương XV > Mục 3 > Tiểu mục 4 (ĐẶT CỌC, KÝ CƯỢC, KÝ QUỸ) > Điều 328`; ranh giới Điều/Khoản đúng (blocks 1481–1483) | **VERIFIED** (offline, dựng lại bằng parser/chunker production) |
| Parent-child | `parent_context_id = 7ee249aa…`; `requires_parent_expansion = true`; generation context = 7 block (Phần, Chương, Mục 3, Tiểu mục 4, tiêu đề Điều, khoản 1, khoản 2) | **VERIFIED** (offline) |
| Review | `review_required = false`, `review_flags = []`, `independent_citation_eligible = false`, `requires_amendment_context = false` (→ chỉ có thể là Source-Checked, không phải ValidatedEvidence, như các chunk khác) | **VERIFIED** (manifest) |
| Identity | `document_id = 91/2015/QH13`, scope `main`, `source_sha256` như trên | **VERIFIED** |
| Input embedding thực tế | `title: 91/2015/QH13 — Bộ luật Dân sự \| text: Hierarchy: … > Điều 328` + `Parent lead-in (source text):` các tiêu đề Phần/Chương/Mục/Tiểu mục + văn bản Điều; `embedding_text_sha256 = e2c9a1b3…` trùng manifest | **VERIFIED** (offline) |
| Namespace/model/dim | `gemini-embedding-2`, `model_revision = null`, 768 chiều, policy `gemini-embedding-2-retrieval-v1`, `phase3c-v1`; namespace row live trùng payload kỳ vọng (runner kiểm trước mỗi lượt) | **VERIFIED** (live cho namespace; offline cho phần còn lại) |
| Có trong **manifest/kế hoạch** | Có (1/5548, đủ điều kiện index) | **VERIFIED** |
| Có trong **Supabase live** | **Không có bằng chứng trực tiếp.** Log ingestion chỉ ghi 889 lần embed thành công trong 5548 chunk (hợp các file `.jsonl`) và **6 trong 10 chunk đã được retrieve live không có dòng embed thành công nào trong log** → vắng log **không** chứng minh vắng trong DB. Cache cục bộ có 5548 vector 768 chiều nhưng khóa tính lại bằng `embedding_cache_key` hiện tại khớp 0/5548 (khóa cũ khác schema) → không ánh xạ được từng chunk. Chunk lân cận cùng Tiểu mục (Điều 329) và nhiều chunk BLDS khác **có** trong DB (live) | **MISSING_EVIDENCE** (UNVERIFIED) |

QUALITY_CONCERN về nội dung embedding (giả thuyết, chưa đo): input embedding của Điều 328, 329 (và 330) **chia sẻ phần lớn tiền tố** (tiêu đề Phần/Chương/Mục/Tiểu mục "ĐẶT CỌC, KÝ CƯỢC, KÝ QUỸ"); chunk chỉ-tiêu-đề `bd5d90dd…` (loại `unresolved`, 1 block, "##### Tiểu mục 4. ĐẶT CỌC, KÝ CƯỢC, KÝ QUỸ") cũng đủ điều kiện retrieve. Chuỗi hierarchy còn có ký tự lạ (`Mục 3 — . BẢO ĐẢM…`). Chưa có số liệu cho thấy điều này làm lệch thứ hạng.

### C. Đường retrieval, theo từng tầng (cho lượt T151439Z, đối chiếu ba lượt trước)
| # | Tầng | Bằng chứng | Phân loại |
|---|---|---|---|
| 1 | Sinh query | Cả 3 lượt sinh 3 query hợp lệ (`status ready`, `legal_issues = deposit, compensation`); mỗi lượt có **query khác nhau** ngoài query đầu (giống nhau) | VERIFIED (live); **QUALITY_CONCERN:** đầu vào retrieval không ổn định giữa các lượt |
| 2 | Cổng nguồn query | Query đầu ("…khi **chấm dứt** hợp đồng thuê nhà…") bị `source_blocked` cả 3 lượt. Replay cổng bằng `_QUERY_TOPICS`: query có chủ đề `termination`, còn điều khoản chỉ có `deposit`+`compensation` (dùng "kết thúc", không "chấm dứt") → chặn. Hai query khác bị chặn vì `landlord_obligation` ("nghĩa vụ … của bên cho thuê") không có trong điều khoản; một query hợp lệ bị `budget_blocked` vì giới hạn 1 query retrieval/điều khoản | **ROOT_CAUSE_CONFIRMED** cho việc query 1 bị chặn; **QUALITY_CONCERN:** cổng chặn đúng theo thiết kế nhưng loại các query tự nhiên; chỉ 1 query chạy retrieval/lượt |
| 3 | Dense search | 1 RPC `search` (6,56 s), `approximate = false`, `POOL_SIZE = 40`. **Artifact không lưu 40 ID hay thứ hạng dense** | **UNVERIFIED / MISSING_EVIDENCE** |
| 4 | Lexical search | RPC dùng `plainto_tsquery('simple', query)` = **AND của mọi từ** trong query. Mô phỏng offline (xấp xỉ bộ tách từ `simple`, KHÔNG phải bằng chứng DB) trên 5548 chunk: **cả 7 query tự nhiên đã lưu cho 0 chunk khớp** (best overlap 12–17 từ trên 14–21 từ; cũng 0 với một truy vấn ngắn 5 từ đối chứng); query ngắn "đặt cọc" khớp 16 chunk gồm Điều 328. Số dòng lexical thực tế **không được lưu** | thiết kế AND = VERIFIED (mã); tác động live = **UNVERIFIED**; **QUALITY_CONCERN** |
| 5 | RRF | `RRF_K = 60`, hợp nhất theo `chunk_id`, sắp theo `(−rrf, chunk_id)`. Nếu nhánh lexical rỗng thì thứ tự RRF = thứ tự dense. Điểm RRF và `branch_ranks` có trong đối tượng nhưng **không** được runner lưu | cơ chế VERIFIED (mã); kết quả **UNVERIFIED** |
| 6 | Top 5 | `retrieved_candidate_count = 40`, `MAX_EXPANDED_PER_QUERY = 5`, `source_checked_context_count = 5`. Thứ tự 5 context = thứ tự trong report | VERIFIED (live) |
| 7 | Parent expansion | 1 `load_evidence` (1,30 s), 5 context mở rộng | VERIFIED (live) |
| 8 | Source check | 5 Source-Checked, 0 ValidatedEvidence (thiết kế) | VERIFIED (live) |
| 9 | Xếp hạng reference (P0) | 64 span trước cắt → cắt 24 (cờ `MVP_REFERENCE_CONTEXT_TRUNCATED`); 5 chunk có mặt | VERIFIED (live) |
| 10 | Hai excerpt gửi Gemini | block 176 (lead-in, khoản 1) + block 181 (`đ)`, khoản 1) của `29/2023/QH15` Điều 18 | VERIFIED (live, theo danh tính); **QUALITY_CONCERN** (xem E) |

**Năm chunk đã retrieve** (ánh xạ qua manifest): lượt T151439Z — `29/2023/QH15` Điều 18 khoản 2 điểm d và g; `91/2015/QH13` Điều 329 (**ký cược**), 479, 477. Lượt T144130Z — Điều 18 khoản 2 điểm e, Điều 21 khoản 4 (`29/2023/QH15`); Điều 329, 481, 482 (BLDS). Lượt T135427Z — 5 context nhưng 3 bị che bởi lỗi cắt trước xếp hạng (đã sửa ở 7i): chỉ thấy Điều 329 và Điều 18.2.d. **Điều 328 không có trong 5 context của hai lượt nhìn thấy đủ (T144130Z, T151439Z); lượt T135427Z không thể kết luận.** Điều 329 xuất hiện ở cả 3 lượt thấy được.

### D. Điều 328 vắng mặt ở đâu? (định vị, không phải nguyên nhân)
- Không nằm trong top 5 sau RRF ở hai lượt thấy đủ (VERIFIED, theo danh tính chunk). Có nằm trong top 40 hay không, và ở hạng nào theo dense/lexical/RRF: **UNVERIFIED** (không lưu). **Không dựng thứ hạng từ 24 reference context.**
- **Tầng xếp hạng/chọn reference không phải nguyên nhân khiến Điều 328 vắng:** replay `_select_reasoning_references` trên pool trước cắt dựng lại từ kế hoạch offline (64 span, thứ tự chunk như trong report) **tái hiện đúng** cặp live (block 176 + 181, chunk `439bc99f`) → replay hợp lệ (caveat: context dựng từ kế hoạch, không phải từ DB). **Oracle:** chèn context Điều 328 vào pool (đầu, cuối, hoặc riêng) thì cùng mã chọn gửi **khoản 2 và khoản 1 của Điều 328** (xếp hạng 1–2). Vậy nếu retrieval đã đưa Điều 328 vào top 5, bước chọn cuối sẽ gửi đúng đoạn. Lỗi nằm trước tầng #6.
- Vì vậy nguyên nhân gốc của việc "Điều 328 không vào top 5" **chưa xác định** (không tầng nào là ROOT_CAUSE_CONFIRMED). Các giả thuyết, xếp theo mức hỗ trợ bởi bằng chứng hiện có (đều chưa kiểm):
  1. **H1 — truy vấn:** query tự nhiên chứa "thuê nhà/hợp đồng thuê"; Điều 328 là điều khoản chung về đặt cọc, không chứa "thuê"; Điều 329 (ký cược trong thuê tài sản) và Luật Nhà ở/Kinh doanh BĐS gần hơn về từ vựng/ngữ nghĩa.
  2. **H2 — nhánh lexical vô hiệu:** AND-mọi-từ khiến nhánh lexical rỗng với query dài; hybrid ≈ dense-only (điều kiện: số dòng lexical thực = 0).
  3. **H3 — input embedding:** tiền tố chung của nhóm Điều 328/329/330 và chunk tiêu đề làm các chunk anh em gần nhau; Điều 329 được ưu tiên.
  4. **H4 — thiếu chunk trong DB:** Điều 328 chưa được ghi vào Supabase (MISSING_EVIDENCE; chưa có dữ kiện ủng hộ hay bác bỏ).

### E. Vấn đề chất lượng ở tầng chọn cuối (dù không gây ra việc vắng Điều 328)
- Hai excerpt gửi cho Gemini là khoản 1 của Điều 18 `29/2023/QH15` ("Bên **bán, cho thuê mua** …" / "Yêu cầu bên **mua, thuê mua** bồi thường thiệt hại…"), **không phải** khoản 2 ("Bên **cho thuê** … / Yêu cầu bên **thuê** bồi thường…" — block 183/187). Trong dữ liệu đã lưu, hai điểm `đ)` (block 181) và `d)` (block 187) **hòa điểm 4/10 từ khóa** (`bồi, thiệt, hại, thường`), cùng với block 2062 (BLDS Điều 477); thứ tự hòa theo vị trí gốc. Cả hai excerpt gửi đi **không chứa "đặt cọc"**. Các từ thông dụng ("để", "quyền", "tiền") cũng tính là khớp. → **QUALITY_CONCERN: nhầm thuê với thuê mua** (đúng ví dụ cần đo ở mục F); P1 ghép cặp **đúng về cấu trúc** nhưng không bảo đảm đúng ngữ nghĩa.
- Phạm vi áp dụng của Điều 18 Luật Kinh doanh bất động sản với thuê phòng của cá nhân: **NEEDS HUMAN REVIEW** (không khẳng định ở đây).

### F. Kế hoạch đánh giá có nhãn (chưa thực thi; chưa báo điểm)
**Bộ truy vấn có nhãn** (≥ 6 truy vấn mỗi nhóm, mỗi truy vấn có 3 biến thể: từ khóa ngắn; câu tự nhiên; query do Gemini sinh thật — tái dùng 7 query đã lưu):
| Nhóm | Ví dụ ý định | Gold (ứng viên, cần duyệt) | Hard negative |
|---|---|---|---|
| Đặt cọc vs ký cược | "đặt cọc là gì", "trả lại tiền cọc" | BLDS Điều 328 | BLDS Điều 329 (ký cược) |
| Thuê nhà vs thuê mua nhà | "bên thuê bồi thường thiệt hại" | BLDS thuê tài sản; Luật Nhà ở phần thuê | Luật KDBĐS Điều 18 khoản 1 (thuê mua) |
| Hoàn cọc vs trả tiền thuê | "hoàn trả cọc khi kết thúc hợp đồng thuê" | Điều 328 khoản 2 | Điều 481 (trả tiền thuê) |
| Bồi thường thiệt hại do người thuê gây ra | "trừ tiền cọc bồi thường hư hỏng" | Điều 328 khoản 2; điều khoản thuê về bảo quản/hư hỏng | điều khoản bồi thường chung không liên quan thuê |
| Điều kiện và ngoại lệ | "trừ trường hợp có thỏa thuận khác" | khoản 2 Điều 328 phần "trừ trường hợp…" | điều khoản không có ngoại lệ |

**Nhãn:** thang 0/1/2 (không liên quan / hỗ trợ / trực tiếp) ở mức chunk **và** khoản/điểm; ≥ 2 người có chuyên môn pháp lý Việt Nam, giải quyết bất đồng; ghi phạm vi áp dụng và hiệu lực. Không dùng bộ này để tinh chỉnh rồi báo như held-out; không dùng cho G5b.

**Chỉ số (định nghĩa, chưa có số):** Recall@{5,10,40} theo gold; MRR; nDCG@K với gain 2/1/0; **context precision** = tỉ lệ trong 2 excerpt gửi Gemini là liên quan *và* đúng loại giao dịch; **answer grounding** (người chấm) = mỗi nhận định của risk/legal note được hỗ trợ bởi excerpt đã gửi. **Chưa báo điểm nào** vì chưa có nhãn và dữ liệu.

### G. Phân biệt lỗi theo tầng mà không đổi production
Ma trận quy kết cho mỗi (query, gold): tầng đầu tiên mà gold vắng/ngoài K là tầng chịu lỗi.
| Lỗi | Phép thử | Cần |
|---|---|---|
| Chunking | gold có trong kế hoạch dựng lại, ranh giới đúng (đã làm cho Điều 328) | offline |
| Có trong DB | `exact_lookup` theo `document_number + article_number` (phương thức chỉ-đọc sẵn có, 0 embedding) | 1 truy vấn Supabase chỉ-đọc, **cần duyệt** |
| Embedding | thứ hạng gold trong nhánh dense riêng, so giữa biến thể query ngắn/dài (cùng chunk, cùng namespace) | lưu 40 ID + hạng dense (telemetry mới), 1 embedding/query, **cần duyệt** |
| Lexical | số dòng và hạng gold của nhánh lexical; mô phỏng offline trước | lưu số dòng lexical; offline sẵn |
| RRF | chạy lại `fuse_candidates` (hàm thuần) trên hạng đã lưu: gold trước/sau hợp nhất | hạng đã lưu; không cần mạng |
| Expansion | gold ∈ top 5 nhưng context thiếu block đúng: so `context_sha256` live với kế hoạch dựng lại | offline + `load_evidence` đã có trong lượt live |
| Chọn cuối | replay `_select_reasoning_references` trên pool trước cắt (đã tái hiện được ở T151439Z) + oracle chèn gold | lưu danh tính + điểm của pool trước cắt (telemetry mới) |

Telemetry còn thiếu (chỉ danh tính/điểm, không lưu văn bản; **chưa triển khai**): 40 ID + hạng theo từng nhánh + `rrf_score`; số dòng lexical; danh tính và điểm của toàn bộ span trước khi cắt 24.

### H. Bằng chứng còn thiếu trước khi đề xuất sửa thuật toán
1. Điều 328 có trong Supabase không (`exact_lookup`).
2. Hạng của Điều 328 trong dense, lexical, sau RRF (top 40) cho các query đã dùng.
3. Số dòng nhánh lexical thực tế với query dài.
4. Nhãn pháp lý của người duyệt: Điều 328 có phải gold cho điều khoản này; phạm vi áp dụng của Luật KDBĐS Điều 18.
5. Nhiều lượt cho cùng query để tách dao động lấy mẫu của Gemini khỏi dao động của retrieval (query sinh ra đổi mỗi lượt).
6. Khóa cache cũ để biết vector Điều 328 đã được tạo (tùy chọn; không quyết định).

### I. Kết luận (không sửa thuật toán; không tuyên bố PASS toàn phần)
- **Kết luận được xác minh:** Điều 328 được parse/chunk đúng, có trong manifest, input embedding và namespace khớp. Điều 328 **không** có trong top 5 của hai lượt thấy đủ. Bước chọn cuối **không** là nguyên nhân (oracle). Query 1 bị chặn do chủ đề `termination` (ROOT_CAUSE_CONFIRMED).
- **Chưa xác minh:** Điều 328 có trong Supabase; hạng ở từng nhánh; tác động thật của lexical AND; nguyên nhân gốc của việc vắng (H1–H4 chỉ là giả thuyết).
- **Quality concern:** query không ổn định giữa các lượt; lexical AND; hòa điểm 4/10 giữa thuê và thuê mua; excerpt gửi đi không chứa "đặt cọc".
- Human review PENDING; G5b BLOCKED/DEFERRED; AI backend READY **không** được tuyên bố.

## 7o. Kiểm tra sự có mặt của Điều 328 trong Supabase (preflight) và chuẩn bị bộ nhãn (2026-11-03)

**Trạng thái: preflight offline XONG; phép kiểm Supabase CHƯA chạy (số lượt truy vấn Supabase thực tế = 0); bộ nhãn UNREVIEWED đã chuẩn bị.** Không gọi Gemini/Embedding, không search/lexical_search, không sửa production/DB/schema/DTO/validator/prompt/ranking, không re-ingest/re-embed, chưa commit.

### 1. Preflight offline của `exact_lookup` — VERIFIED OFFLINE
- **Tham số** (`SupabaseLegalVectorRepository.exact_lookup`, `legal_vectors.py`): `namespace`, `document_number`, `article_number`, `clause_number`, `point_label`, `limit` (1–40); phải có ít nhất một bộ lọc, nếu không `ValueError`. Gọi RPC `legal_rag_exact_lookup` (migration `0005`).
- **Ràng buộc namespace:** RPC chỉ chạy khi `legal_rag_namespaces.payload − 'namespace_id'` của `p_namespace_id` **bằng đúng** `p_namespace` được truyền; nếu không, `RAISE EXCEPTION 'invalid exact lookup'`. Truy vấn lọc `c.namespace_id = p_namespace_id`.
- **Chỉ đọc:** hàm plpgsql `SECURITY INVOKER`, thân chỉ là một `SELECT` (`RETURN QUERY`) trên `legal_rag_chunks` JOIN `legal_rag_documents`; `GRANT EXECUTE` chỉ cho `service_role`, thu hồi của `anon/authenticated`. Không tạo embedding, không insert/update/delete.
- **Bộ lọc thực tế:** `document_number` so với `legal_rag_documents.payload→metadata→document_number`; `article_number` so với cột `c.article_number`; **chỉ trả chunk có `retrieval_candidate_eligible = true`** và có dòng document khớp `(document_id, source_sha256)`.
- **Đối chiếu với manifest/kế hoạch dựng lại:** `metadata.document_number = "91/2015/QH13"`; chunk có `document_id = 91/2015/QH13` và `article_number = "328"` là **đúng một** (`a1a60731c0ebeb0c26b64f259a98a4cca55b1f96ba0da9512a0cc9d3e07f8ce2`, loại `article`, scope `main`, `source_sha256 = e2c7cef6…`, đủ điều kiện index). Phép kiểm do đó kỳ vọng **1 dòng**.
- **Retry/timeout/số lần gọi:** `_rpc` lặp theo `max_attempts` (mặc định 3, nhưng script đặt `max_attempts = 1`, không retry); client Supabase của runner có timeout PostgREST 15 s; script bọc `ReadOnlyRepository(max_calls = 1)` nên lần gọi thứ hai bị chặn trước khi tới DB (có test).
- **Phân biệt kết quả:**
  | Tình huống | Cách nhận biết | Phân loại |
  |---|---|---|
  | Chunk tồn tại đúng | 1 dòng, `chunk_id` (đầy đủ), `document_id`, `scope_id`, `source_sha256`, `article_number` đều khớp manifest | `PRESENT_VERIFIED` |
  | Không dòng nào | mảng rỗng | `NOT_FOUND_IN_APPROVED_LOOKUP` |
  | Có dòng nhưng sai chunk / thừa dòng / sai hình dạng | mọi dòng được kiểm, không dòng nào được coi là thành công riêng | `INCONCLUSIVE` |
  | Lỗi truy vấn, thiếu quyền, namespace không khớp, timeout | `LegalVectorStoreError` với mã an toàn (không phân biệt được nguyên nhân: namespace sai và tham số sai cùng thông báo `invalid exact lookup`) | `INCONCLUSIVE` |
  | Cấu hình project sai / thiếu khóa | host khác `fntbymywgrjrdghqmixp.supabase.co` hoặc manifest không khớp hash | `BLOCKED` (trước khi tạo client) |
- **"Chunk tồn tại nhưng khác namespace"** không thể thấy qua lookup này (lọc theo namespace; sai namespace gây lỗi). **Giới hạn ngữ nghĩa của NOT_FOUND:** rỗng có thể do chunk vắng, dòng `legal_rag_documents` vắng hoặc lệch `source_sha256`, `retrieval_candidate_eligible = false`, hoặc `metadata.document_number` khác — nên **NOT_FOUND không tự chứng minh ingestion thất bại**; cần thêm đối chiếu (ví dụ cùng lookup cho Điều 329, vốn đã thấy trong retrieval live) để phân biệt.
- **Kết luận preflight: ĐỦ ĐIỀU KIỆN, không BLOCKED.** `exact_lookup` hỗ trợ phép kiểm, không cần đổi production.

### 2. Có chạy `exact_lookup` không?
**Không — và lý do là hạn chế của môi trường, không phải của phép kiểm.** Lệnh cần khóa service-role từ `.env`/môi trường mà agent không được đọc hay in (`AGENTS.md`); các lượt live trước đều do chủ dự án chạy trong terminal của họ. Số lượt truy vấn Supabase thực tế của bước này: **0**.
Đã chuẩn bị công cụ một-lần `backend/scripts/phase3_db_presence.py` (20 test, giả lập, không mạng): mặc định **offline**, chỉ in kế hoạch; gọi thật chỉ khi có `--execute-readonly-authorized`. Kế hoạch offline đã chạy và in `expected_chunk_id = a1a60731c0eb…8ce2`, `calls_if_executed = 1`, `retries = 0`, `gemini_calls = 0`, `embedding_calls = 0`, `writes = 0`.
Lệnh để chủ dự án chạy (PowerShell, từ `backend`, `.venv`; **đúng một lần**, không lặp khi lỗi):
```
.\.venv\Scripts\python.exe -m scripts.phase3_db_presence --manifest <đường dẫn full-run-manifest.json> --execute-readonly-authorized
```
Đầu ra chỉ gồm metadata (namespace_id, chunk_id, document_id, article_number, source_sha256, số dòng, trạng thái, `elapsed_ms`); không có khóa, vector hay văn bản. `exact_lookup` **không trả** số chiều embedding (chỉ ghi giá trị khai báo trong namespace: 768).

### 3–5. Kết quả xác minh trong DB và giả thuyết H4
- **Kết quả: CHƯA CÓ** (phép kiểm chưa chạy) → Điều 328 trong Supabase vẫn **UNVERIFIED**.
- **H4 (Điều 328 chưa có trong Supabase): chưa thể loại trừ.** Sau khi chạy: `PRESENT_VERIFIED` loại trừ H4 (đối với sự có mặt, `retrieval_candidate_eligible = true` và document khớp hash, không loại trừ việc vector thiếu/sai); `NOT_FOUND` không tự chứng minh H4; `INCONCLUSIVE`/`BLOCKED` không đổi gì.
- Lưu ý: `PRESENT_VERIFIED` không kiểm vector (cột embedding) — H4 mở rộng "chunk có dòng nhưng vector thiếu/sai" vẫn cần kiểm riêng.

### 6. Bộ dữ liệu gán nhãn đã chuẩn bị — UNREVIEWED
- `docs/ai/RETRIEVAL_EVAL_LABELING_RUBRIC.md`: rubric 0/1/2 ở mức chunk và khoản/điểm, quy tắc reviewer, chỉ số.
- `docs/ai/RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl`: **30 truy vấn, 6/nhóm × 5 nhóm** (đặt cọc vs ký cược; thuê vs thuê mua; hoàn cọc vs trả tiền thuê; bồi thường hư hỏng do bên thuê; điều kiện và ngoại lệ). Mỗi dòng có biến thể ngắn và tự nhiên, `gemini_saved` (7 query đã lưu, ở nhóm 3 và 4; không sinh mới), gold ở mức chunk và khoản/điểm, hard negative (ví dụ Điều 329 ký cược, Điều 18 khoản 1 Luật KDBĐS về thuê mua), ghi chú loại giao dịch / phạm vi áp dụng / hiệu lực.
- `chunk_id` đều là ID đầy đủ lấy từ manifest đã duyệt (test đối chiếu từng ID với manifest và với điều khoản được ghi). **Mọi nhãn là `UNREVIEWED`, `reviewer_approved = false`, kể cả Điều 328; `held_out = false`, `use_for_g5b = false`.** Test dataset: 6.
- Giới hạn: nhãn là đề xuất của AI; một số (ví dụ không có thời hạn hoàn cọc trong BLDS, phạm vi Luật KDBĐS với phòng trọ) là giả thuyết cần reviewer.

### 7. Bằng chứng còn thiếu cho H1–H3
- **H1 (query):** hạng của Điều 328 theo từng biến thể query (ngắn/tự nhiên/Gemini) — cần 40 ID + hạng dense mỗi query (telemetry mới) và nhãn đã duyệt.
- **H2 (lexical):** số dòng thực của `lexical_search` với query dài (chưa lưu); mô phỏng offline chỉ là xấp xỉ.
- **H3 (input embedding):** so sánh vector/khoảng cách giữa Điều 328, 329, 330 và chunk tiêu đề; cần đọc vector từ DB hoặc cache khóa cũ (khóa tính lại hiện khớp 0/5548) — chưa làm; so sánh các biến thể input embedding đòi re-embed (ngoài phạm vi, cần duyệt và namespace riêng, liên quan D-16).
- Tất cả cần nhiều lượt cho cùng query để tách dao động của Gemini khỏi dao động của retrieval.

### 8. Quyết định đề xuất tiếp theo (không tự triển khai)
1. Chủ dự án chạy **một lần** `phase3_db_presence.py` với cờ authorized; gửi lại JSON (chỉ metadata).
2. Nếu `PRESENT_VERIFIED`: chuyển sang telemetry 40 ID + hạng theo nhánh + số dòng lexical (chỉ danh tính), rồi một lượt dense-only/lexical-only chỉ-đọc cho các query trong bộ nhãn **sau khi** reviewer duyệt gold.
3. Nếu `NOT_FOUND`: chạy cùng lookup cho Điều 329 (đã thấy live) để đối chứng trước khi kết luận về ingestion; chỉ khi đó xem xét ingest bổ sung (cần duyệt riêng, D-12/D-16).
4. Nếu `INCONCLUSIVE`: không lặp tự động; điều tra mã lỗi an toàn trước.
5. Song song: tìm reviewer pháp lý để duyệt bộ nhãn (điều kiện cần cho mọi con số Recall/MRR/nDCG).
6. Chưa đề xuất sửa thuật toán retrieval/lexical/ranking cho đến khi có các bằng chứng trên.

## 7p. Retrieval Ranking Diagnostics — telemetry quan sát từng tầng (offline, 2026-11-03)

**Phạm vi:** chỉ offline, chỉ instrument ở runner. Không gọi Gemini/Supabase/Embedding, không chạy lại Tier 2, không sửa production, validator, prompt, DTO, schema, DB, Query Gate, ranking, RRF, P1; không commit. **Human review = PENDING; G5b = BLOCKED/DEFERRED; không tuyên bố FULL PASS hay AI backend READY.**

### 1. Kiến trúc retrieval thực tế (đọc từ mã, không giả định)
| Bước | File / hàm | Kết quả trung gian | Giữ ID / rank / score? |
|---|---|---|---|
| Query | `GeminiLegalQueryGenerator` → Query Gate `_bind_legacy_query` (`mvp_contract_review.py`) | 1 query/điều khoản được retrieve | — |
| Embedding | `GeminiEmbeddingProvider.embed_query` (trong `HybridRetrievalService.retrieve`) | vector 768 chiều | không đưa ra ngoài (không ghi) |
| Dense | `SupabaseLegalVectorRepository.search` → RPC `legal_rag_search` (migration 0004) | ≤ 40 hàng `{chunk_id, document_id, scope_id, distance, payload}` | **hàng thô chỉ tồn tại tới khi `fuse_candidates` dùng xong**; `distance` bị bỏ sau đó |
| Lexical | `…lexical_search` → RPC `legal_rag_lexical_search` (0005) | ≤ 40 hàng `{…, score, payload}` | như trên; `score` bị bỏ |
| RRF | `fuse_candidates` (`legal_retrieval.py`) | `RetrievedCandidate` có `branch_ranks`, `rrf_score` | **giữ** rank từng nhánh và điểm RRF; **bỏ** điểm thô |
| Top-K | `candidates[:MAX_EXPANDED_PER_QUERY]` (= 5) trong `_retrieve_query` | 5 candidate đi `expand` | `retrieve()` đã trả **toàn bộ** danh sách fused (tối đa 80); phần còn lại bị bỏ sau `[:5]` |
| Expansion | `HybridRetrievalService.expand` → `load_evidence` + `expand_candidate` | `ContextExpandedCandidate` (có `blocked_reason_codes`) | `chunk_id` giữ nguyên |
| Source check | `validate_reference_context` / `validate_expanded_evidence` | Source-Checked / ValidatedEvidence | số lượng và mã chặn được ghi vào `query_attempts` của report |
| Reference selection | `_prepare_clause` → `_ranked/_select_reasoning_references` | 2 excerpt gửi Gemini | danh tính đã có (mục 7m) |

**RRF thực tế (VERIFIED, mã):** `score = Σ_nhánh 1 / (RRF_K + rank)`, `RRF_K = 60`, **rank bắt đầu từ 1** (`enumerate(…, 1)`), mỗi nhánh cắt ở `POOL_SIZE = 40`, nhánh `exact` chỉ chạy khi có định danh (runner không dùng); sắp theo `(−rrf_score, chunk_id)` nên **hòa điểm thì chunk_id tăng dần**; một chunk xuất hiện ở nhiều nhánh được gộp thành một mục (khóa `chunk_id`), còn trùng `chunk_id` **trong cùng một nhánh** hoặc lệch danh tính giữa các nhánh làm `ValueError` (không lọc âm thầm); candidate không đủ điều kiện làm `ValueError` ở bước fuse, còn lọc `retrieval_candidate_eligible` và `namespace_id` xảy ra **trong SQL** trước khi hàng về Python.
**Ngữ nghĩa điểm (VERIFIED, SQL):** dense `distance` = pgvector `<=>` (khoảng cách cosine), quét chính xác, `ORDER BY` tăng dần rồi `chunk_id` → **thấp = gần hơn**; lexical `score` = `ts_rank_cd`, `ORDER BY` giảm dần → **cao = tốt hơn**.
**Định danh:** dense, lexical và fused dùng cùng `chunk_id` (chuỗi 64 hex từ ingestion); `chunk_id` không đổi khi expansion (`expand` giữ `candidate.chunk_id`; mọi fragment ngữ cảnh cha mang `chunk_id` của chunk con được retrieve). Chunk cha là `parent_context_id` thuộc không gian ID riêng (`legal_rag_contexts`), không xuất hiện như chunk ứng viên.

### 2. Điểm mất observability (trước thay đổi)
1. Điểm thô dense/lexical và hạng từng nhánh không được lưu (artifact chỉ có `retrieved_candidate_count`).
2. Danh sách fused (tối đa 80) bị cắt còn 5 ngay sau `retrieve()`; 75 ứng viên còn lại không được ghi.
3. `rrf_score` và `branch_ranks` có trong đối tượng nhưng runner không đọc.
4. Số context bị chặn có trong report nhưng không gắn với danh tính chunk.

### 3. Thiết kế telemetry mới (chỉ ở runner; mọi trường là id/đếm/hạng/điểm)
- `ReadOnlyRepository(on_result=…)`: đọc **hàng đã được repository trả về** của `search` và `lexical_search` (không thêm gọi, không sửa hàng) → `Diagnostics.record_branch` → `RetrievalObserver`.
- `TimedRetrieval` (đã bọc `retrieve`/`expand`): ghi danh sách fused do `retrieve()` trả về và đối số/kết quả của `expand()`; lỗi production được **ném lại nguyên vẹn**, lỗi của diagnostic bị chứa (`_safely`).
- Mỗi lần retrieval: `attempt_index`, `namespace_id`, `query_sha256` (băm, không có văn bản), nhánh `dense` / `lexical` (`returned_count`, `limit`, từng candidate `{rank, chunk_id, document_id, scope_id, article_number, clause_number, point_label, score}`, `score_field`, `score_direction`, nguồn ngữ nghĩa điểm), `fused` (từng candidate `{fused_rank, chunk_id, dense_rank, lexical_rank, exact_rank, rrf_score, rrf_components, components_match_score, tie_group_size, selected_for_expansion, namespace_matches}`; kiểm tra `ids_equal_union_of_observed_branches` và `branch_rank_mismatches`), `expansion` (`top_k_limit`, `selected_chunk_ids`, khớp với `fused[:K]`, `expanded_candidate_count`, `blocked_reason_code_counts`), `rrf` (công thức/K/gốc rank/hòa điểm), `targets` (11 chunk theo manifest: Điều 328, 329, 330, 477, 479, 481, 482 BLDS; Điều 18 khoản 1, 18.2.d, 18.2.g, 21.4 Luật KDBĐS) và `summary` (`target_chunk_328_present`, `target_chunk_328_rank`, câu quan sát trung tính).
- Trạng thái từng tầng của mỗi target: `OBSERVED` (có hạng/điểm), `NOT_RETURNED_WITHIN_K` (nhánh đã quan sát và trả `returned_count` hàng ≤ `limit`; kèm `branch_exhausted` nếu nhánh trả ít hơn giới hạn), `FILTERED` (nhánh trả nhưng vắng trong danh sách fused — chưa gặp), `UNAVAILABLE` (tầng không quan sát được, ví dụ lỗi trước khi tới nhánh), `INCONCLUSIVE` (hình dạng lạ, namespace không khớp). **Không có trạng thái "vắng trong DB"** — `NOT_RETURNED_WITHIN_K` chỉ nói về một lần truy vấn.
- `analyze_case` thêm `retrieval_diagnostics` = `attempts` + `report_attempts` (đếm của chính service, khóa bằng băm query, gồm `source_checked_context_count`, `validated_evidence_count`, `context_block_reason_counts`).
- Giới hạn ghi: ≤ 40 identity mỗi nhánh (đúng `POOL_SIZE`), ≤ 80 fused. Không ghi vector, văn bản, query, prompt, payload, khóa. Các trường chỉ nhận chuỗi khớp mẫu id (`[0-9A-Za-z./:_-]`) — chuỗi khác thành `null`.
- Thiết kế không thêm request: Gemini và DB giữ nguyên số lần gọi, giới hạn chỉ-đọc và `method_call_cap` giữ nguyên (có test so sánh có/không observer).

### 4. Files thay đổi
- `backend/scripts/phase3_retrieval_diagnostics.py` (mới): quan sát và phân loại, không phụ thuộc production ngoài hằng `POOL_SIZE`, `RRF_K`, `MAX_EXPANDED_PER_QUERY`.
- `backend/scripts/phase3_live.py`: `ReadOnlyRepository.on_result`, `Diagnostics.record_branch/retrieval`, `TimedRetrieval` ghi fused/expansion, `analyze_case` thêm `retrieval_diagnostics`, `execute_live` tạo observer (nếu không đọc được target từ manifest thì chạy tiếp không có target).
- `backend/app/tests/ai/test_phase3_retrieval_diagnostics.py` (mới, 25 test).
- Không sửa file production nào.

### 5. Test và mutation
- Targeted: 25 test cho 24 mục yêu cầu (dense-only, lexical-only, cả hai, khử trùng, thứ tự RRF, hòa điểm, loại ngoài Top-K, 328 chỉ ở dense, chỉ ở lexical, fused hạng > 5, hạng trong 5, repository rỗng, lỗi/timeout, từ chối source check, thiếu điểm, không bịa hạng, riêng tư, không đổi kết quả, không tăng yêu cầu Gemini, không tăng gọi DB, giữ chỉ-đọc/cap, lỗi diagnostic bị chứa, không nhầm namespace, oracle replay).
- **Mutation: 19/19 mutant bị bắt** (bỏ dense rank, bỏ lexical rank, đảo thứ tự fused, sai công thức RRF, ghi nhầm chunk_id, đổi `NOT_RETURNED_WITHIN_K` thành "ABSENT_FROM_DB", tắt bộ lọc riêng tư, bịa điểm khi thiếu, bỏ kiểm namespace, rank gốc 0, hoán đổi nhánh, tie size luôn 1, luôn "exhausted", Top-K lệch 1, thêm một gọi DB, bỏ nối observer, không ghi fused, nuốt lỗi production, diagnostic lỗi không được chứa). Các file được khôi phục sau mỗi mutant.
- Gate: product suite **1617 passed, 20 skipped, 0 failed** (trước đó 1592, +25); legacy `3 failed, 7 passed` (3 lỗi đã biết, không sửa); toàn bộ `3 failed, 1624 passed, 20 skipped`; Ruff, `pip check`, `git diff --check` sạch.
- Test dùng repository giả và `fuse_candidates` thật; **chưa có lượt live nào dùng telemetry này** → hành vi trên Supabase thật (hình dạng hàng thô thực tế) là UNVERIFIED cho đến lượt live riêng.

### 6. Trường OBSERVED và UNAVAILABLE
- **OBSERVED sau lượt live tới (khi chạy):** danh tính + hạng + điểm thô của ≤ 40 hàng mỗi nhánh; danh sách fused đầy đủ với `dense_rank`, `lexical_rank`, `rrf_score`, thành phần RRF tính lại chính xác; hòa điểm; top-K; số context bị chặn theo mã.
- **UNAVAILABLE (không đổi production thì không có):** thứ hạng/độ gần của các chunk ngoài top 40 của mỗi nhánh (RPC đã `LIMIT 40`); điểm và hạng khi nhánh bị lỗi; vector truy vấn (cố ý không ghi); điểm lexical khi `plainto_tsquery` rỗng (nhánh trả 0 hàng); thời gian xếp hạng RRF cục bộ.
- **Replay offline trên artifact đã lưu (Task 6):** bốn artifact Tier 2 hiện có **không chứa** `retrieval_diagnostics` → danh tính/hạng top 40 và hạng dense/lexical/RRF của Điều 328 là **UNAVAILABLE**; không dựng lại từ 24 reference context. Quan sát được từ report: cả ba lượt có retrieval đều có `retrieved_candidate_count = 40`, `expanded = 5`, `source_checked = 5`, `validated_evidence = 0`; hai trong ba lượt có một context mang mã chặn `REVIEW_REQUIRED` / `UNKNOWN_CONTEXT_REVIEW` (chỉ số đếm, không rõ chunk nào). `retrieved_candidate_count = 40` đúng bằng một nhánh đầy (hợp = 40) — **phù hợp** với việc nhánh lexical không thêm chunk mới ngoài top 40 dense (kể cả khi rỗng), nhưng **không chứng minh** điều đó.

### 7. Read-only / non-interference
Observer chỉ đọc hàng/danh sách đã có; không thêm gọi Gemini/Supabase/Embedding; không đổi payload, thứ tự, retry, timeout, budget, cap, namespace, eligibility, hash validation, RRF, Query Gate, ranking hay P1. Test xác nhận hàng gốc không bị sửa, kết quả fused giống hệt có/không observer, `repo.calls` giống nhau, `ledger.operations` giống nhau, cap `database_call_cap` và `repository_write_forbidden` vẫn hoạt động. Lỗi production (timeout, `ValueError`…) được truyền nguyên đối tượng; lỗi diagnostic không làm hỏng pipeline.

### 8. Điều 328 trong Supabase
**PRESENT_VERIFIED (LIVE)** theo một `exact_lookup` chỉ-đọc do chủ dự án chạy và cung cấp kết quả: `91/2015/QH13`, Điều 328, `chunk_id a1a60731c0eb…8ce2`, scope `main`, `source_sha256 e2c7cef6…`, 1 hàng, 0 hàng khác, 1 lần gọi. Giả thuyết **H4 (thiếu dòng Điều 328) được loại trừ trong phạm vi phép kiểm này**. Chưa chứng minh vector lưu đúng hoặc có chất lượng tốt; số liệu đó chưa được ghi lại vào repo (kết quả do chủ dự án cung cấp trong yêu cầu) — nên coi là **nhập từ người dùng, chưa có artifact kèm theo**.

### 9. Giả thuyết còn mở
- **H1 (query):** MỞ. Cần hạng Điều 328 trong dense/lexical/fused theo từng biến thể query (telemetry mới sẽ cho, chưa chạy).
- **H2 (lexical AND làm rỗng nhánh lexical):** MỞ. Bằng chứng gián tiếp: `retrieved_candidate_count = 40` ở ba lượt và mô phỏng offline; cần `lexical.returned_count` thật.
- **H3 (input embedding làm các chunk anh em Điều 328/329/330 gần nhau):** MỞ. Cần hạng/khoảng cách dense của 328/329/330 và (tùy chọn) so vector; telemetry mới cho hạng và `distance`, không cho vector.
- Không kết luận nguyên nhân khi chưa có bằng chứng tương ứng.

### 10. Kế hoạch kiểm chứng live riêng (CHƯA thực hiện; cần duyệt riêng)
Phép kiểm tối thiểu: **một** lượt Tier 2 (case P3-C05, cùng ngân sách) với telemetry mới — không thêm request nào so với một lượt Tier 2 thường. Đọc ra: (a) hạng và `distance` dense của 328/329/330 và Điều 18; (b) `lexical.returned_count` và có 328 không; (c) hạng fused/RRF của 328 và `tie_group_size`; (d) mã chặn context theo chunk. Vì query sinh ra đổi giữa các lượt, nên 3 lượt cho cùng điều khoản sẽ tách được dao động; sau đó (khi reviewer duyệt gold) mới chạy các query trong bộ nhãn. Tiêu chí quyết định theo tầng: 328 không có trong dense top 40 → hướng embedding/query (H1/H3); có trong dense nhưng hạng > 5 sau fuse → fusion/top-K; có trong fused ≤ 5 → bước sau. Chưa đề xuất sửa thuật toán.

## 7q. Retrieval Quality Investigation — lexical, dense, query gate, thí nghiệm offline (2026-11-03)

**Phạm vi:** nghiên cứu + thí nghiệm offline. Không gọi Gemini/Supabase/Embedding, không chạy Tier 2, không sửa production, migration, Query Gate, RRF, Top-K, ranking, DTO/schema/validator/prompt, `AI_PIPELINE.md`; không re-embed/re-ingest; không duyệt gold; chưa commit. **Mọi số liệu dưới đây là chẩn đoán mô tả trên tham chiếu UNREVIEWED, không phải chỉ số chất lượng (Recall/MRR/nDCG chưa tính). Human review = PENDING; G5b = BLOCKED/DEFERRED; Phase 3 FULL PASS = NOT CLAIMED.**

### 1. Bằng chứng từ lượt Tier 2 mới nhất (`…T161146Z_ad98c90b`, artifact do chủ dự án chạy, có telemetry 7p) — VERIFIED LIVE
- Query được chấp nhận (băm SHA-256 khớp văn bản): "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà". Hai query còn lại bị `source_blocked`.
- Dense `returned_count = 40` (`distance` thấp = gần hơn, khoảng 0,282–0,343); lexical `returned_count = 0`; fused = 40; top-K = 5; `expanded = 5`.
- Điều 328 BLDS: dense hạng 29 (`distance` 0,33996), fused hạng 29; Điều 329: hạng 2 (0,29811); Điều 330: hạng 10 (0,32535); Điều 477: hạng 8; 479: hạng 4; 482: hạng 5; 481: hạng 19; Luật KDBĐS 18.2.d: hạng 1 (0,28203), 18.2.g: hạng 14, 21.4: hạng 11; Điều 18 khoản 1 (thuê mua) không nằm trong top 40 dense của chunk đích đã theo dõi. Top 5 fused = dense top 5 (Luật KDBĐS 18.2.d, Điều 329, Luật Nhà ở Điều 172 khoản 4, Điều 479, Điều 482).
- Độ trễ (23,3 s): Gemini query 11,0 s; Gemini selection 6,0 s; embedding 1,45 s; RPC `search` 3,41 s; RPC `lexical_search` 0,30 s; `load_evidence` 1,07 s. **Một mẫu** — không suy ra phân phối.
- Telemetry ghi nhận một thiếu sót nhỏ của chính nó: bộ lọc ID cũ làm rơi `document_id` có chữ Việt (ví dụ `…/NĐ-CP`) thành `null`; đã sửa mẫu ID ở runner (`\w`), test vẫn xanh. Artifact này vẫn giữ `chunk_id` đầy đủ nên không mất thông tin quy kết.

### 2. TASK A — Vì sao lexical trả 0 ứng viên
**Mã/SQL (VERIFIED, `migrations/0005`):** `plainto_tsquery('simple', query)` → cấu hình `simple` không có stopword, không stemming, không `unaccent`, không tách từ tiếng Việt: **mỗi âm tiết là một lexeme**, nối bằng toán tử **AND** (`&`), trùng lặp được gộp. tsvector của chunk = `to_tsvector('simple', payload→chunk→source_text)` (chỉ văn bản chính của chunk, không gồm tiêu đề/phân cấp ngoài `source_text`); chỉ mục GIN cùng biểu thức. Truy vấn và chỉ mục dùng **cùng** bộ phân tích nên không có chênh lệch chuẩn hóa ở mức cấu hình. Bộ lọc: `namespace_id`, `retrieval_candidate_eligible`; **không** lọc trạng thái tài liệu hay hash (khác `exact_lookup`). Kế hoạch dựng lại: 5548/5548 chunk đều đủ điều kiện → bộ lọc không làm rơi ứng viên nào. Xếp hạng `ts_rank_cd` giảm dần rồi `chunk_id`, `LIMIT 40`.
**Mô phỏng offline (SIMULATION, KHÔNG phải PostgreSQL; không có PG cục bộ):** token = chữ thường `[^\W_]+`.
- Query live có **16 âm tiết khác nhau**; AND của cả 16 → **0 chunk**, khớp quan sát live (hiệu chuẩn duy nhất: mô phỏng 0 = live 0).
- Điều 328 chỉ chứa 7/16 âm tiết (`về, việc, trừ, tiền, từ, đặt, cọc`); thiếu `quy, định, khấu, bồi, thường, thiệt, hại, thuê, nhà`. Câu hỏi dùng "khấu trừ" nhưng Điều 328 viết "được trừ".
- **Cặp âm tiết đã làm AND rỗng:** `khấu+đặt`, `khấu+cọc`, `bồi+cọc`, `thiệt+cọc`, `hại+cọc` — không chunk nào trong 5548 chứa đồng thời "cọc" và "bồi"; "khấu" xuất hiện ở 9 chunk, không cái nào có "đặt/cọc". `cọc+đặt` → 16 chunk (gồm 328); `cọc+đặt+trừ` → 5; `cọc+đặt+trừ+tiền` → 3 (gồm 328); `cọc+thuê` → 7 (không gồm 328).
- Qua 62 truy vấn khác nhau (query live, 8 query Gemini đã lưu, biến thể ngắn/tự nhiên của 30 truy vấn): chiến lược hiện tại cho **0 kết quả ở 77% truy vấn**, trung vị 0 chunk khớp; Điều 328 nằm trong tập khớp ở 1,6% truy vấn.
- Unicode: 50/5548 chunk (chủ yếu `61/2024/QH15`, `105/2025/NĐ-CP`) có `source_text` không ở dạng NFC; không chứa Điều 328/329/330; query ở NFC. Không phải nguyên nhân của ca này; rủi ro nhỏ cho các chunk đó (UNVERIFIED với PG).
- **Kết luận (có bằng chứng):** nguyên nhân lexical = 0 là toán tử AND trên câu hỏi dài, kết hợp với việc từ vựng của câu hỏi (khấu trừ, bồi thường, thuê nhà) không cùng xuất hiện trong chunk nào chứa "đặt cọc". Đây là hạn chế của **cách dùng**, không phải lỗi dữ liệu hay bộ lọc. Hiệu lực của nó trên PG thật ngoài ca này vẫn UNVERIFIED.

**So sánh chiến lược lexical (SIMULATION; query live; 5548 chunk; hạng chỉ là proxy idf, không phải `ts_rank_cd`):**
| Chiến lược | RPC | Chunk khớp | Điều 328 trong tập khớp | Ghi chú |
|---|---|---|---|---|
| A. AND cả câu (hiện tại) | 1 | 0 | không | khớp live |
| B. OR mọi âm tiết | 1 | 4576 (82% corpus) | có, nhưng không vào top 40 theo proxy | âm tiết phổ biến chiếm ưu thế; nguy cơ nhiễu lớn |
| C1. AND bỏ âm tiết dừng (df > 15%) | 1 | 0 | không | rút gọn không đủ |
| C2. AND 4 âm tiết idf cao nhất | 1 | 0 | không | |
| D. OR các cụm dữ liệu-điều khiển (`đặt cọc`, `thường thiệt`, `thiệt hại`, `bồi thường`) | 1 | 320 | có; không vào top 40 theo proxy (kém cụm "bồi thường thiệt hại") | cụm chọn bằng df/collocation, không giả định pháp lý |
| E. A + tối đa 3 sub-query cụm | ≤ 4 | 67 | có | + tối đa 3 RPC (~0,3 s/RPC ở lượt live) |
Qua 62 truy vấn: D và E cho 0 kết quả ở 27% / 18% truy vấn (so với 77%); Điều 328 nằm trong tập khớp ở 35,5% (59% trong nhóm truy vấn mà gold đề xuất UNREVIEWED có 328). B luôn khớp (98%) nhưng vì khớp gần như mọi chunk — không mang thông tin. **Đây không phải Recall.**
Rủi ro đã thấy: OR trả quá nhiều ứng viên (RPC vẫn `LIMIT 40`, nhưng thứ hạng quyết định); phụ thuộc `ts_rank_cd` thật; DB latency tăng theo số sub-query; đổi ngữ nghĩa truy vấn.

### 3. TASK B — Dense: vì sao Điều 328 đứng sau Điều 329
Chỉ mô tả input embedding và đối chiếu `distance` đã ghi; **không tính cosine, không dựng embedding, không dùng mô hình khác**.
- Dải `distance` của 40 ứng viên hẹp: 0,282–0,343 (độ trải 0,061). Khoảng cách 329 (hạng 2) → 328 (hạng 29) là 0,042 ≈ **69% độ trải toàn top 40** → xếp hạng dense rất nhạy với những thay đổi nhỏ của truy vấn (giả thuyết).
- Input embedding: Điều 328 = 1064 ký tự (≈ 364 token ước lượng); 329 = 849 (≈ 280); 330 = 814 (≈ 267). Tiền tố chung (tiêu đề văn bản + phân cấp + lead-in cha) khoảng 320 ký tự ≈ 30% input của 328 và 38% của 329; hai chuỗi chia sẻ 175 ký tự đầu giống hệt (174 với 330). Tiền tố của 328, 329, 330 đều chứa "ĐẶT CỌC, KÝ CƯỢC, KÝ QUỸ".
- Phủ từ khóa (đếm âm tiết, **không phải điểm embedding**), theo bốn nhóm của câu hỏi: đặt cọc / khấu trừ / bồi thường thiệt hại / thuê nhà. Top 5 dense đều chứa "thuê" trong phần thân; 4/5 chứa "bồi thường (thiệt hại)". **Điều 328**: thân chứa "đặt cọc" và "trừ", **không chứa "bồi thường", "thuê", "nhà"** (7/16 âm tiết của query trong input). **Điều 329**: "thuê" trong thân + "đặt cọc" trong tiền tố (6/16). **Điều 330**: "bồi thường thiệt hại" + "trừ" trong thân + "đặt cọc" trong tiền tố (11/16, hạng 10).
- Sự xếp hạng không được giải thích đơn thuần bởi mức trùng âm tiết: Spearman giữa `distance` và số âm tiết query trong input embedding trên 40 ứng viên = −0,11 (yếu; chỉ mô tả, mẫu 40 trong một lượt).
- Hard negatives nhiều cụm chung với query hơn 328: Điều 18.2.d (5/16 trong thân + 2 trong tiền tố, hạng 1), 172.4 Luật Nhà ở (9/16, hạng 3), 330 (9–11/16). Điều 328 (7/16) ít hơn nhiều chunk top 5.
- Query Gemini thiên về "bồi thường/khấu trừ/thuê nhà" hơn "đặt cọc": 3 trên 4 nhóm khái niệm của câu hỏi không có trong Điều 328 (chỉ "đặt cọc" khớp). **Đây là giải thích phù hợp với dữ liệu, chưa được kiểm chứng bằng thí nghiệm query cố định.**
- Không kết luận mô hình embedding kém: một lượt, một query, nhãn chưa duyệt.
**Giả thuyết kiểm chứng được bằng query cố định (sau này):** (D1) với query ngắn "đặt cọc" Điều 328 vào top 5 dense; (D2) với query tự nhiên không có "bồi thường/thuê nhà" Điều 328 tăng hạng; (D3) tiền tố chung làm 328/329/330 gần nhau (kiểm bằng hạng 3 chunk trên nhiều query, không cần đọc vector).

### 4. TASK C — Query Gate và sinh query
- Replay `_QUERY_TOPICS` (đúng hàm production) trên 3 query của lượt mới nhất; tag chủ đề của điều khoản: {compensation, deposit}.
  | Query | Chủ đề trong query | Ngoài điều khoản | Kết quả |
  |---|---|---|---|
  | "Điều kiện hoàn trả… khi **chấm dứt** hợp đồng thuê nhà theo pháp luật Việt Nam" | deposit, termination | termination | `source_blocked` — điều khoản dùng "kết thúc", gate so khớp regex theo từ, không hiểu đồng nghĩa |
  | "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà" | compensation, deposit | — | chấp nhận (query đầu tiên đủ điều kiện) |
  | "Nghĩa vụ hoàn trả tiền đặt cọc của bên cho thuê khi kết thúc hợp đồng" | deposit, landlord_obligation | landlord_obligation | `source_blocked` — chủ đề `landlord_obligation` kích hoạt bởi "nghĩa vụ … của bên cho thuê"; điều khoản không dùng từ "nghĩa vụ" dù về nội dung mô tả nghĩa vụ của Bên cho thuê |
- **Vì sao một query đi tới retrieval:** `selected = [các query có tag nguồn][:max_retrieval_queries_per_clause]` — lấy **query đủ điều kiện đầu tiên theo thứ tự Gemini**, không xếp hạng chất lượng; query đủ điều kiện còn lại thành `budget_blocked`. **Giá trị 1 là lựa chọn của các script chạy (`phase3_live`, `run_ai_engine_live_mvp`, `run_multipage_ai_engine_e2e`); mặc định của service là 3** (cho phép 1–3). Trong bốn lượt Tier 2 có retrieval, query được retrieval khác nhau mỗi lượt (đầu vào retrieval không ổn định) và thứ tự do Gemini quyết định.
- Mỗi query thêm cho retrieval ≈ +1 `count_tokens` + 1 embedding + 1 RPC `search` + 1 `lexical_search` + 1 `load_evidence` ≈ +6 s theo lượt live này (retrieve 5,17 s, expand 1,10 s).
- Đề xuất (chưa làm, không đụng Gate production): (1) **truy vấn lexical tách khỏi truy vấn ngữ nghĩa**, dựng xác định từ chính văn bản điều khoản (cụm có trong nguồn), không thêm định danh pháp lý; (2) **chọn query đa dạng** trong ngân sách cố định (ưu tiên query phủ nhóm khái niệm khác nhau thay vì "đầu tiên đủ điều kiện"); (3) **diễn giải có nguồn**: ánh xạ đồng nghĩa hẹp, có kiểm chứng (kết thúc ≈ chấm dứt) chỉ như đề xuất cần duyệt, vì nới gate làm tăng nguy cơ query không bám nguồn; (4) giữ nguyên quy tắc không thêm số hiệu luật hay giả định luật áp dụng.

### 5. TASK D — Thí nghiệm offline (cách chạy và giới hạn)
Công cụ: `backend/scripts/phase3_retrieval_experiments.py` (+ 16 test; 9/9 mutant bị bắt: AND↔OR, bỏ collocation, bỏ lọc âm tiết dừng, bỏ tie-break, đảo dấu Spearman, sai vị trí quét, bỏ fusion production, tắt ngưỡng dừng). Chạy (offline, từ `backend`, `.venv`; cần corpus repo cũ **chỉ đọc**, manifest đã duyệt, `attempt` dense đã lưu và bộ query):
```
.\.venv\Scripts\python.exe -m scripts.phase3_retrieval_experiments --corpus <legal-corpus> --manifest <full-run-manifest.json> --dense-attempt <attempt.json> --dataset ..\docs\ai\RETRIEVAL_EVAL_QUERIES_UNREVIEWED.jsonl --out <result.json>
```
Nó tự kiểm: kế hoạch dựng lại = manifest, băm query = artifact. Giới hạn: tokenization xấp xỉ PostgreSQL; hạng lexical là proxy; chọn cụm theo df/collocation của corpus; chỉ có **một** danh sách dense thật (một query) nên không đo được dense cho query khác (**UNAVAILABLE**); các chỉ số chỉ là mô tả.

### 6. TASK E — Counterfactual RRF (`fuse_candidates` production; dense THẬT, lexical TỔNG HỢP)
**Nhãn: SYNTHETIC COUNTERFACTUAL — không phải kết quả đo từ Supabase.** `RRF_K = 60`, K = 5 giữ nguyên.
- Chỉ dense (THẬT): fused = thứ tự dense; Điều 328 hạng **29**; muốn vào top-K phải K ≥ **29** (≈ 6 lần hiện tại; tăng số context mở rộng/`load_evidence`).
- Một lần xuất hiện ở lexical (kể cả hạng 40) đẩy 328 lên **hạng 1** (điểm `1/89 + 1/100 = 0,0212` > điểm tối đa của chunk một nhánh `1/61 = 0,0164`): hai nhánh cùng trúng luôn thắng. Quét hạng lexical 1, 2, 3, 5, 10, 20, 40 đều cho hạng 1 khi lexical chỉ có 328.
- **Pha loãng:** nếu lexical trả 40 hàng không chứa 328 (ví dụ B/D/E mô phỏng), 328 tụt từ 29 xuống **55** vì các hàng chỉ có ở lexical (điểm tới 1/61) vượt nó. Nhánh lexical kém xếp hạng có thể **làm xấu** kết quả.
- Lexical = chỉ cụm "đặt cọc" (16 chunk khớp mô phỏng, 1 chunk cũng nằm trong dense): 328 → hạng **2** ở **mọi** vị trí của nó trong 16 hàng (tốt nhất = xấu nhất = 2); top 5 mới = Luật Nhà ở Điều 89 khoản 3, **328**, Luật Nhà ở Điều 116 khoản 1, Luật KDBĐS 18.2.d, Luật Bảo vệ quyền lợi người tiêu dùng Điều 47 khoản 1; bị đẩy ra: **Điều 329 (xuống hạng 6)**, Luật Nhà ở 172.4, Điều 479, Điều 482. Hard-negative tham chiếu trong top 5: 1. Các chunk lexical mới là điều khoản "đặt cọc" của chế độ khác (nhà ở xã hội/huy động vốn/người tiêu dùng) → rủi ro áp dụng, NEEDS HUMAN REVIEW.
- Reranker: dải `distance` hẹp và thứ hạng nhạy với từ vựng → một reranker nhẹ (hoặc xếp hạng theo metadata) đáng cân nhắc ở mức **đề xuất**, nhưng không có bằng chứng định lượng nào ở đây để chọn nó.

### 7. TASK F — Ma trận quyết định (giả thuyết, chưa có benchmark; không chọn "tốt nhất")
Thang: bằng chứng (S mạnh / M vừa / W yếu), lợi ích kỳ vọng, rủi ro hồi quy, độ trễ/chi phí, độ phức tạp (L thấp / M / H cao), rủi ro pháp lý.
| Phương án | Bằng chứng | Lợi ích kỳ vọng | Hồi quy | Độ trễ / chi phí | Phức tạp | Rủi ro áp dụng pháp lý | Tương thích |
|---|---|---|---|---|---|---|---|
| Query rewriting (có nguồn) | M (query đổi mỗi lượt; Gate chặn) | tăng ổn định | giảm bám nguồn nếu nới gate | +0–1 request Gemini | M | thấp nếu không thêm định danh | cần đổi Gate/prompt |
| Lexical OR/rút gọn | M (AND=0; mô phỏng) | hồi sinh nhánh lexical | nhiễu, pha loãng | +0 request; RPC ~0,3 s | M (cần tham số lexical riêng) | trung bình (điều khoản "đặt cọc" khác chế độ) | đổi `retrieve()` |
| Multi-query search | M (không ổn định; cap=1 ở runner) | tăng coverage | tăng nhiễu fuse | ≈ +6 s/query, +2 embedding/query | M | thấp | service đã hỗ trợ cap 1–3 |
| RRF tuning (K, trọng số) | W | chưa rõ | khó dự đoán | 0 | L | — | không đề xuất khi chưa benchmark |
| Top-K expansion | M (K=29 cho 328) | đưa 328 vào ngữ cảnh | tăng nhiễu/chi phí | +load_evidence lớn hơn, nhiều excerpt | L | tăng số đoạn cần duyệt | thay hằng số; ảnh hưởng ranking cuối |
| Metadata-aware ranking | W | giảm nhầm ký cược/thuê mua | cần nhãn/quy tắc | ~0 | M | cao nếu quy tắc sai | ngoài kiến trúc hiện tại |
| Lightweight reranker | W | có thể | thêm phụ thuộc | +1 mô hình/request | H | trung bình | mới |
| Embedding input redesign | W (giả thuyết tiền tố chung) | chưa rõ | đổi toàn bộ vector | re-embed 5548 chunk | H | — | cần D-16, namespace mới |
| Re-embedding | W | chưa rõ | rủi ro cao | chi phí embedding + thời gian | H | — | không nên trước khi có benchmark |

### 8. Hai phương án ưu tiên để kiểm chứng tiếp (giả thuyết, chưa phải kết luận)
1. **Truy vấn lexical riêng, ngắn, có nguồn** (cụm/từ khóa lấy từ chính điều khoản; tách khỏi truy vấn ngữ nghĩa) — nhắm hồi sinh nhánh lexical (AND=0 ở 77% truy vấn; counterfactual cho thấy một lần trúng nâng 328 lên top 5, và cũng cho thấy rủi ro pha loãng/nhiễu).
2. **Đa dạng hóa truy vấn ngữ nghĩa trong ngân sách cố định** (2–3 query phủ các nhóm khái niệm khác nhau, hợp nhất bằng RRF giữa các query) — nhắm tính không ổn định của query và độ nhạy của dense.
(Reranker/metadata/re-embedding để sau, khi có nhãn đã duyệt.)

### 9. TASK G — Kế hoạch đánh giá (dùng bộ 30 query, nhãn AI KHÔNG là gold)
- **Cần reviewer pháp lý trước:** 8 truy vấn có gold ở Luật KDBĐS/Luật Nhà ở (RQ-201–206, RQ-402, RQ-504) — kiểm tra phạm vi áp dụng; 17 truy vấn có gold chứa Điều 328 (RQ-101–106, 301–305, 401–404, 501, 502) — xác nhận Điều 328 là gold và khoản/điểm; 11 truy vấn có hard negative thuộc Luật KDBĐS/Nhà ở (thuê mua) — kiểm tra là negative thật.
- **Quy tắc so sánh:** cùng bộ query, cùng namespace, cùng `POOL_SIZE`, chạy mọi chiến lược trên cùng đầu vào; chỉ khác biến cần thử; cố định query (không sinh lại bằng Gemini) để tách dao động.
- **Chỉ số (khi nhãn đã duyệt):** Recall@5, Recall@10, MRR@10, nDCG@10, Precision@5; đánh giá **applicability** (có áp dụng cho cá nhân cho thuê phòng trọ) tách khỏi **semantic relevance**; báo cáo kèm khoảng tin cậy và số truy vấn mỗi nhóm.
- **Latency/chi phí:** ghi `latency_breakdown_ms`, số RPC, số embedding/query, số context mở rộng cho từng chiến lược.
- **Test fixture kỹ thuật (đã có, không cần phán quyết pháp lý):** 16 test cho công cụ thí nghiệm, 25 test cho telemetry, 6 test cho bộ dữ liệu.
- Không tuyên bố G5b đạt.

### 10. Còn chưa biết
Thứ hạng thật của `ts_rank_cd` và số dòng lexical với query ngắn trên PG thật; dense của các query khác (chỉ có một danh sách); Điều 328 có đúng là gold; vector chất lượng; tác động của Unicode non-NFC (50 chunk); phân phối độ trễ; phạm vi áp dụng của Luật KDBĐS/Nhà ở.

### 11. Bước thí nghiệm có phê duyệt tối thiểu tiếp theo (CHƯA thực hiện)
**Probe truy vấn cố định, chỉ-đọc, không dùng Gemini sinh nội dung:** cho ≤ 10 query cố định (ví dụ "đặt cọc", câu tự nhiên về hoàn cọc, 3–4 query Gemini đã lưu), với mỗi query: 1 `count_tokens` + 1 embedding + 1 `search` + `lexical_search` với **chuỗi ngắn riêng** (ví dụ "đặt cọc") gọi trực tiếp repository, không `load_evidence`, ghi telemetry 7p. Tổng ≤ 20 request embedding + 20 RPC. Không thay đổi production (cần thêm chế độ "probe" cho runner — chưa viết). Cho biết: hạng dense của 328/329/330 theo từng dạng query (H1/D1–D3), số dòng và hạng lexical thật của query ngắn (nhánh lexical có sống không), và liệu hai phương án ưu tiên có cơ sở thực.

## 7r. Fixed-Query Retrieval Probe — thiết kế và triển khai OFFLINE (2026-11-04)

**Trạng thái: đã triển khai và kiểm thử offline; CHƯA chạy live (0 request Gemini/Embedding, 0 truy vấn Supabase).** Không sửa production, Query Gate, RRF, ranking, migration, schema; không re-embed/re-ingest; chưa commit. **Human review = PENDING; G5b = BLOCKED/DEFERRED; Phase 3 FULL PASS = NOT CLAIMED.**

### 1. Preflight (đọc mã, VERIFIED OFFLINE)
- **Embedding:** `GeminiEmbeddingProvider.embed_query` = **2 request** tới mô hình embedding (1 `count_tokens` + 1 `embed_content`), mỗi request đi qua `on_request` của `Ledger` (đặt trước khi gửi); `max_attempts = 1` do runner đặt; cấu hình bị ép khớp namespace (`verify_embedding_settings`) và cần `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED`.
- **Repository:** `search(VectorSearchRequest)` → RPC `legal_rag_search` (quét chính xác, `distance` thấp = gần); `lexical_search(namespace, query, limit)` → RPC `legal_rag_lexical_search` (`plainto_tsquery('simple')`, `ts_rank_cd`); cả hai giới hạn 40 (`POOL_SIZE`) và tự kiểm namespace trong SQL (payload namespace phải bằng đúng payload truyền vào). `SupabaseLegalVectorRepository(max_attempts=1)` → không retry; client của runner có timeout PostgREST 15 s.
- **Fusion:** probe gọi đúng `fuse_candidates` production (qua `scripts.phase3_retrieval_experiments.fuse`) trên **hàng thật**; không có cài đặt RRF thứ hai (test kiểm danh tính hàm).
- **Chỉ-đọc:** mọi truy cập DB đi qua `ReadOnlyRepository` (chỉ `search`/`lexical_search` được dùng; cap số lần gọi; gọi ghi/phương thức khác bị chặn trước khi tới DB). Phát hiện khi viết test: `ReadOnlyRepository` đếm **theo lần truy cập thuộc tính**, nên giữ `repository.search` một lần rồi gọi nhiều lần sẽ đếm 1 và bỏ qua cap — probe dùng `lambda request: repository.search(request)` để mỗi lần gọi qua proxy (có test và mutant bắt lỗi này).
- Không gọi `load_evidence`, `exact_lookup`, Gemini sinh query hay Reasoning; không ghi DB.

### 2. Cấu hình truy vấn cố định (khớp mục đã chốt)
**Semantic (3):** S1 "đặt cọc"; S2 "hoàn trả tiền đặt cọc khi kết thúc hợp đồng thuê nhà"; S3 "Quy định về việc khấu trừ tiền bồi thường thiệt hại từ tiền đặt cọc thuê nhà" (đúng query của lượt live `…T161146Z`).
**Lexical (tách riêng khỏi semantic; kết quả luôn gắn `semantic_id` + `lexical_id`):**
| id | loại | văn bản | dùng cho |
|---|---|---|---|
| `LX_short` | short | "đặt cọc" | S1 (đồng thời là baseline của S1), S2, S3 |
| `LX_orig_S2`, `LX_orig_S3` | original_and (baseline AND hiện tại) | nguyên văn S2 / S3 | S2 / S3 |
| `LX_ph_tien_dat_coc` | phrase | "tiền đặt cọc" | S2, S3 |
| `LX_ph_ket_thuc_hop_dong` | phrase | "kết thúc hợp đồng" | S2 |
| `LX_ph_boi_thuong_thiet_hai` | phrase | "bồi thường thiệt hại" | S3 |
| `LX_ph_khau_tru` | phrase | "khấu trừ" | S3 |
Mọi cụm đều là **chuỗi con nguyên văn của query nguồn** (test kiểm), không thêm căn cứ pháp luật hay số hiệu văn bản. Cụm được chọn trước theo mô phỏng mục 7q: không chết (AND ≠ 0 chunk) và không tràn (≤ ~200 chunk khớp); mô phỏng chỉ để chọn cấu hình, không phải kết quả.
Mỗi cấu hình đánh giá = (semantic) × ({dense-only} ∪ các lexical hợp lệ của semantic đó): tính **offline** từ hàng đã lấy, không thêm request.

### 3. Ngân sách (chính xác) và việc tách kế hoạch
| Kế hoạch | Semantic | Request embedding-model | `search` | `lexical_search` | Tổng RPC DB | Ước tính chi phí embedding (forecast, không phải trần hóa đơn) |
|---|---|---|---|---|---|---|
| **A (lõi)** | 3 | 6 (3 `count_tokens` + 3 `embed_content`) | 3 | 3 (`LX_short`, `LX_orig_S2`, `LX_orig_S3`) | **6** | ≤ 0,000614 USD |
| **B (mở rộng, phê duyệt riêng)** | 0 | 0 | 0 | 4 (4 cụm) | **4** | 0 |
Cả hai: 0 `load_evidence`, 0 request Gemini sinh nội dung, 0 ghi, 0 retry. Gộp hai kế hoạch = 10 RPC; vì vượt ngân sách của A nên **tách**, mỗi kế hoạch cần phê duyệt riêng và **không tự tăng cap**. Kế hoạch B chạy sau A và dùng danh sách dense (identity theo thứ tự) đã lưu trong `result.json` của A (`--dense-from`), dựng lại hàng từ manifest; không embed lại. Ước tính thời gian (một lượt live trước): ~5 s mỗi semantic query + ~0,3 s mỗi RPC lexical → A ≈ 16–20 s.

### 4. Đầu ra và giới hạn quan sát
- Mỗi cấu hình: `fused_count`, hạng dense/lexical/fused của Điều 328/329/330, top 5 (chunk_id, nhãn, hạng từng nhánh), `top5_jaccard_with_dense_only`, `entered_top5`, `displaced_from_dense_only_top5`, số và danh sách `reference_hard_negatives` (từ danh sách tham chiếu UNREVIEWED); mỗi nhánh: `returned_count`, danh tính + hạng + điểm thô của ≤ 40 hàng; mỗi lời gọi: `elapsed_ms`; sổ request và chi phí từ `Ledger`.
- **Phân biệt ba lớp:** (1) hiện diện/hạng của chunk đích (chẩn đoán); (2) độ liên quan của truy xuất; (3) khả năng áp dụng pháp lý. Probe chỉ đo lớp (1). **Không tính Recall/MRR/nDCG**; không đọc gold (chỉ `hard_negatives` tham chiếu); kết quả mang cờ `metrics = NOT_COMPUTED…` và `interpretation_guard`: Điều 328 lên top 5 **không** là bằng chứng cải thiện chất lượng.
- Bắt buộc liệt kê chunk bị đẩy xuống và hard negative được đẩy lên (đã có trường riêng).
- Giới hạn: chỉ top 40 mỗi nhánh; không có `load_evidence` nên không thấy kiểm tra nguồn/mã review; fusion tính offline trên hàng thật — cấu hình "lexical khác semantic" **chưa tồn tại trong production** (production dùng một query cho cả hai nhánh) nên đây là thí nghiệm có dữ liệu thật nhưng ghép theo thiết kế đề xuất; một lượt cho mỗi kế hoạch → chưa biết độ biến thiên của embedding giữa các lần chạy; không đưa ra kết luận pháp lý.
- Kết quả không chứa vector, khóa, văn bản đoạn luật hay văn bản query (query nằm trong mã, kết quả chỉ ghi id).

### 5. Điều kiện dừng (đều dừng hẳn, không thử lại)
Mọi ngoại lệ của embedding/repository; HTTP 401/403/429 hoặc `provider_rate_limited` (Ledger dừng); chạm cap request/token/chi phí/số lần gọi DB; thao tác lạ hoặc model chưa có giá; hàng sai hình dạng (ghi nhận, lỗi fusion được ghi riêng và không làm thêm request). Kết quả một phần được giữ lại (`status = STOPPED`, `stop` chỉ có giai đoạn, loại ngoại lệ và mã an toàn).

### 6. Files và kiểm thử
- Mới: `backend/scripts/phase3_probe.py`; `backend/app/tests/ai/test_phase3_probe.py` (17 test: ngân sách chính xác; query cố định và cụm nguyên văn; không embed hai lần; Budget từ chối trước khi gọi; mặc định offline không tạo client/provider; live cần cờ + out-dir ngoài repo + kế hoạch B cần dense đã lưu; xác minh namespace/host; kế hoạch A đúng 3/3/3 lời gọi và fusion bằng `fuse_candidates` production; entered/displaced/hard negative; lỗi embedding/DB/lexical dừng đúng, không retry, không lộ thông điệp lỗi; không có vector/khóa/văn bản/query/metric; chỉ đọc hard negative, không đọc gold; không gọi sinh nội dung/`load_evidence`/ghi; đường `execute` với Supabase và embedding giả: chỉ RPC `legal_rag_search`/`legal_rag_lexical_search`, 0 đọc bảng, 6 request embedding, artifact ngoài repo; kế hoạch B không embed/search).
- **Mutation: 14/14 mutant bị bắt** (một mutant ban đầu sống — cờ hard negative của từng mục top 5 — đã bổ sung assertion): giữ `search` một lần, embed không dedup, bỏ Budget, nuốt lỗi, bỏ lexical khỏi fusion, đảo `entered`, tắt cờ hard negative, giữ vector trong kết quả, nâng limit lexical/dense, bỏ kiểm out-dir, cụm không gắn với query, bỏ kiểm namespace của `--dense-from`, lộ thông điệp ngoại lệ.
- Gate: product suite **1650 passed, 20 skipped, 0 failed** (trước 1633, +17); legacy `3 failed, 7 passed` (3 lỗi đã biết); toàn bộ `3 failed, 1657 passed, 20 skipped`; Ruff, `pip check`, `git diff --check` sạch. Kế hoạch offline đã chạy trên manifest thật (xác minh hash/namespace, giải 11 target) và in đúng bảng ngân sách trên.

### 7. Phương án live tối thiểu đề xuất (CHƯA chạy; cần bạn duyệt riêng)
**Chạy kế hoạch A một lần** (6 request embedding + 6 RPC; ≤ ~0,0006 USD forecast). Lệnh (PowerShell, từ `backend`, `.venv`; cần `GEMINI_API_KEY`, `GEMINI_EMBEDDING_LIVE_REQUESTS_ENABLED=true`, cấu hình Supabase như Tier 2):
```
$M = "E:\project\safenest-ai\backend\.tmp-legal-ingestion\full-run-manifest.json"
.\.venv\Scripts\python.exe -m scripts.phase3_probe --plan A --manifest $M --out-dir "$env:LOCALAPPDATA\safenest-phase3" --execute-probe-authorized
```
Chạy mặc định (không cờ) chỉ in kế hoạch. Gửi lại `result.json` (chỉ id/hạng/điểm). Kế hoạch B chỉ sau khi xem kết quả A và duyệt riêng (`--plan B --dense-from <result.json của A>`).

### 8. Cần người duyệt
Phê duyệt chạy A (và sau đó B); xác nhận danh sách hard negative tham chiếu; reviewer pháp lý duyệt gold trước khi dùng bất kỳ chỉ số nào; đánh giá khả năng áp dụng của các chunk mới xuất hiện ở top 5 (ví dụ điều khoản "đặt cọc" của Luật Nhà ở / Luật Bảo vệ quyền lợi người tiêu dùng) — NEEDS HUMAN REVIEW.

## 7s. Source-grounded lexical query — POC sau cờ, mặc định OFF (offline, 2026-11-04)

**Phạm vi:** triển khai và kiểm thử OFFLINE. Không gọi Gemini/Embedding/Supabase, không chạy Tier 2 hay probe live, không đổi RRF (`k = 60`), Top-K (5), giới hạn ứng viên (40), Query Gate, DB/migration/schema, DTO, validator, prompt; không re-embed/re-ingest; chưa commit/push; **cờ không được bật ở đâu**. **Human review = PENDING; G5b = BLOCKED/DEFERRED; không tuyên bố Phase 3 FULL PASS hay AI backend READY.**

### 1. Bằng chứng nền (Plan A thật, do chủ dự án chạy; artifact `phase3_probe_A_20261104T002401Z_80edf627`)
Dense hạng của Điều 328: S1 = 1, S2 = 13, S3 = 29. Lexical "đặt cọc" trả 16 hàng (Điều 328 hạng 1); lexical nguyên văn S2, S3 trả 0 hàng. Giữ nguyên query dense và đổi lexical thành "đặt cọc": fused hạng 328 = 1 / 2 / 2. Đây là hàng Supabase thật + `fuse_candidates` production; **hạng cải thiện không chứng minh liên quan pháp lý hay khả năng áp dụng**.

### 2. Thiết kế (nhỏ nhất, tương thích ngược)
- `HybridRetrievalService.retrieve(query, …, lexical_query=None)`: tham số tùy chọn **chỉ thay văn bản của nhánh lexical**. `None` = hành vi cũ (một query cho cả hai nhánh). Dense (cùng vector, cùng một embedding), RRF, giới hạn, bộ lọc và số RPC không đổi.
- `LegalLexicalQueryBuilder` (`app/services/legal_lexical_query.py`, mới, không LLM, không DB, không mạng): nhận **văn bản nguồn của điều khoản** và **query ngữ nghĩa đã qua Gate**, trả về tối đa **một** cụm danh mục (`LexicalConcept(topic, phrase)`) hoặc `None`.
- `MvpContractReviewService(…, lexical_query_builder=None)`: khi có builder, `_retrieve_query` gọi `retrieve(semantic, lexical_query=phrase)`; khi không có concept, gọi đúng như cũ. Chỉ chạy bên trong `_retrieve_query`, tức chỉ với query **đã qua Query Gate** (query bị chặn không tới builder lẫn retrieval).
- Cờ: `LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED` (mặc định **false**; chỉ `1/true/yes/on` bật). `lexical_builder_from_env()` trả `None` khi tắt. Runner Phase 3 truyền builder từ cờ; không nơi nào khác được nối.

### 3. File thay đổi
- Production (tối thiểu, sau cờ): `backend/app/services/legal_retrieval.py` (+tham số `lexical_query`), `backend/app/services/mvp_contract_review.py` (+`lexical_query_builder`, +`_lexical_arguments`, +1 dòng gọi), `backend/app/services/legal_lexical_query.py` (mới).
- Runner/công cụ đánh giá: `backend/scripts/phase3_live.py` (`Empty/ErrorRetrieval` và `TimedRetrieval` nhận `**options`; nối builder theo cờ), `backend/scripts/phase3_retrieval_diagnostics.py` (ghi *băm* và cờ có-override, không ghi văn bản), `backend/scripts/phase3_probe.py` (bỏ chỉ số hard-negative; thêm `replay`), `backend/scripts/phase3_retrieval_experiments.py` (bỏ hợp hard-negative), `backend/scripts/risk_heldout_v2.py` (phân loại module mới trong test phủ phụ thuộc: không đổi dự đoán).
- Test mới: `backend/app/tests/ai/test_legal_lexical_query.py` (35). Test probe cập nhật.

### 4. Cách chọn concept (deterministic, có giới hạn)
1. Ứng viên là các cụm danh mục chủ đề (không phải số hiệu/căn cứ pháp luật): `deposit` (đặt cọc, tiền cọc), `compensation` (bồi thường thiệt hại, bồi thường), `termination` (chấm dứt hợp đồng, chấm dứt), `repair` (sửa chữa, hư hỏng), `electricity`, `water`, `privacy`; mỗi cụm ≤ 4 âm tiết (constructor từ chối cụm dài hơn).
2. Cụm phải xuất hiện **nguyên văn** trong **thân** điều khoản (loại tiêu đề, như `title_only_topics`), khớp nguyên từ, không phân biệt hoa/thường.
3. Dấu hiệu phủ định/ngoại lệ ("không", "chưa", "miễn", "ngoại trừ", "trừ trường hợp", "trừ khi") loại phần **đứng sau** nó trong cùng câu: "Tiền đặt cọc được hoàn trả, trừ trường hợp bồi thường thiệt hại" giữ "đặt cọc"; "không thu tiền đặt cọc" loại "đặt cọc".
4. Chủ đề phải được **chính query ngữ nghĩa nhắc tới** (chủ đề chỉ có trong câu trả lời AI mà không có trong hợp đồng không bao giờ được chọn; chủ đề chỉ có trong hợp đồng mà query không hỏi cũng không).
5. Ưu tiên = thứ tự catalog (thể chế cụ thể trước); trong một chủ đề, cụm ưa thích trước. Chỉ trả **một** cụm vì AND hai chủ đề ("đặt cọc" + "bồi thường") khớp 0 chunk.
6. Không concept → `None`.

### 5. Chính sách fallback
Không concept (hoặc cờ OFF) → gọi `retrieve(semantic_query)` đúng như hiện tại: lexical dùng cùng query, có thể trả 0 hàng như cũ (không tệ hơn trạng thái hiện hành). Lexical trả 0 hàng với cụm ngắn → fusion chỉ còn dense (như cũ). Lỗi RPC lexical → đi theo đường lỗi hiện hành (`RETRIEVAL_SERVICE_UNAVAILABLE`…), báo cáo giống hệt khi tắt (có test).

### 6. Kết quả cờ OFF / ON (offline, fake)
- **OFF:** `retrieve(query)` không đối số phụ; product suite đúng như trước thay đổi (1650 passed khi chỉ có code, trước khi thêm test mới); báo cáo, thứ tự, số request không đổi.
- **ON:** `retrieve(query_ngữ_nghĩa, lexical_query="đặt cọc")`; dense vẫn nhận đúng query ngữ nghĩa (một `embed_query`, `limit = 40`, `approximate = False`); lexical nhận cụm ngắn; hai RPC như cũ (`search`, `lexical_search`), không `load_evidence` mới, không embedding mới; báo cáo (tham chiếu, cờ, thứ tự) **giống hệt** khi retrieval giả bỏ qua cụm — nên mở rộng ngữ cảnh cha, kiểm nguồn, P1, validator không bị ảnh hưởng.
- **Telemetry:** chỉ ghi `lexical_query_override` (bool) và băm SHA-256; không ghi cụm hay văn bản hợp đồng.

### 7. Kiểm thử và mutation
- Test mới 35 (builder: trích "đặt cọc" khi có nguyên văn, biến thể "tiền cọc", không concept, ưu tiên theo catalog, chủ đề chỉ có ở query, tiêu đề, 5 tình huống phủ định/ngoại lệ, chủ đề khác tiền cọc (sửa chữa/điện/nước/chấm dứt/vào phòng), giới hạn độ dài, so khớp nguyên từ, tốc độ, cờ; dịch vụ: OFF/ON, fallback, báo cáo đồng nhất, số request, Gate không bị bypass, mỗi điều khoản dùng đúng văn bản của mình, lỗi lexical; truy xuất: chỉ đổi văn bản lexical, fusion == `fuse_candidates`, từ chối lexical rỗng, hằng số 40/60/5; telemetry; module không import mô hình/mạng/DB).
- **Mutation: 16/16 bị bắt** (không loại tiêu đề, bỏ phủ định, bỏ ràng buộc theo query, bỏ ranh giới từ, đảo ưu tiên, bỏ kiểm độ dài, cờ mặc định ON, phân biệt hoa/thường, builder chạy khi chưa cấu hình, dùng query ngữ nghĩa làm lexical, đưa query làm nguồn, đổi query dense, bỏ lexical_query, cho phép lexical rỗng, telemetry làm rơi tùy chọn, runner luôn nối builder).
- Gate: product suite **1687 passed, 20 skipped, 0 failed** (trước 1650); legacy `3 failed, 7 passed` (3 lỗi đã biết); toàn bộ `3 failed, 1694 passed, 20 skipped`; Ruff, `pip check`, `git diff --check` sạch.
- Chưa kiểm chứng: hành vi trên Supabase thật với cờ ON (chưa có lượt live nào).

### 8. Replay offline từ artifact Plan A (KHÔNG phải live validation của cờ mới)
Dựng lại hàng từ danh tính + thứ hạng đã lưu rồi fuse bằng `fuse_candidates` production: **8/8 cấu hình trùng hoàn toàn fusion live đã lưu** (hạng, số ứng viên, top 5). Cấu hình "dense semantic + lexical `đặt cọc`" chính là điều cờ ON sẽ làm cho các điều khoản chứa "đặt cọc".
| Semantic | Hạng fused 328 / 329 / 330 — baseline | — lexical "đặt cọc" | Vào top 5 | Bị đẩy khỏi top 5 |
|---|---|---|---|---|
| S1 "đặt cọc" | 1 / 2 / 5 | 1 / 10 / 13 | Luật Nhà ở Đ89 khoản 3; Luật KDBĐS Đ17 khoản 4 | 329, 330 |
| S2 (hoàn trả…) | 13 / 2 / — | 2 / 6 / — | 328; Luật KDBĐS Đ23 khoản 5; Đ25 khoản 2 | 329; Luật Nhà ở Đ171; Luật KDBĐS 18.2.e |
| S3 (khấu trừ…) | 29 / 2 / 10 | 2 / 4 / 18 | Luật Nhà ở Đ89 khoản 3; 328 | 479, 482 |
Lexical nguyên văn dài trả 0 hàng cho S2, S3 nên fusion không đổi (328 vẫn 13 và 29). Lưu ý chất lượng: chunk chỉ-tiêu-đề của BLDS ("Tiểu mục 4…", `ĐNone`) nằm trong top 5 của S1 ở cả hai cấu hình; các chunk lexical mới là điều khoản "đặt cọc" của chế độ khác (nhà ở xã hội, kinh doanh bất động sản, huy động vốn) — **khả năng áp dụng cho thuê phòng cá nhân là NEEDS HUMAN REVIEW**. Điều 328 lên top 5 ở cả ba query **chưa** là cải thiện chất lượng.

### 9. Nhãn hard-negative trong probe — nguyên nhân và xử lý
Nguyên nhân XÁC ĐỊNH: probe/Plan A và công cụ thí nghiệm 7q lấy **hợp** `hard_negatives` của mọi dòng bộ nhãn UNREVIEWED thành một tập toàn cục. Điều 328 là hard negative ở 3 dòng (RQ-306, RQ-503, RQ-506: truy vấn về trả tiền thuê/ký cược) và là gold ở 17 dòng khác (không dòng nào vừa gold vừa negative), nên bị gán `reference_hard_negative = true` cho cả S1–S3 (329, 330 cũng vậy). Vai trò hard negative là **theo từng truy vấn** và chưa được duyệt; S1–S3 không phải dòng của bộ nhãn. **Xử lý:** bỏ chỉ số hard-negative gộp khỏi probe và thí nghiệm (trạng thái **INCONCLUSIVE/EXCLUDED**, ghi trong kết quả), thay bằng `diagnostic_target` (chunk đích đang theo dõi); probe không còn đọc bộ dữ liệu nhãn. Không sửa nhãn gold, không phán quyết applicability. **Hiệu đính:** các con số "hard-negative" ở 7q (mục 6) và 7r/Plan A (`reference_hard_negatives_*`) **không hợp lệ** và không được dùng so sánh chất lượng; `entered`/`displaced` giữ nguyên vì không phụ thuộc nhãn.

### 10. Rủi ro chưa giải quyết
- **Áp dụng pháp lý:** nhánh lexical mới kéo vào điều khoản "đặt cọc" của các chế độ khác; relevance ≠ applicability ≠ provenance; Source-Checked không thành ValidatedEvidence; `legal_status` vẫn "chưa xác minh hiệu lực pháp lý và phạm vi áp dụng".
- **Pha loãng/nhiễu:** cụm ngắn có thể khớp nhiều chunk; hạng thật theo `ts_rank_cd` chỉ biết cho "đặt cọc" (16 hàng); các cụm khác trong catalog (sửa chữa, tiền điện…) chưa được đo trên PG thật.
- **Đẩy khỏi top 5:** Điều 329/330 và các điều khoản thuê (479, 482) có thể bị đẩy xuống; chưa biết điều nào mới là gold.
- **Mẫu nhỏ:** một lượt probe, ba query; không có nhãn đã duyệt; chưa có Recall/MRR/nDCG.
- Catalog hẹp (7 chủ đề) và nhận diện phủ định theo dấu hiệu từ khóa, không phân tích cú pháp.

### 11. Phép kiểm end-to-end nhỏ nhất tiếp theo (CHƯA chạy; cần duyệt riêng)
**Một lượt Tier 2 case P3-C05 với cờ ON** (`LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED=true` chỉ trong terminal của lượt đó), cùng ngân sách như một lượt Tier 2 thường (không thêm request nào). Đọc: `lexical_query_override = true`, `lexical.returned_count`, hạng fused của 328 (so với baseline do telemetry 7p ghi), top 5, hai excerpt gửi Gemini và AI risk; so với lượt cờ OFF. Chỉ để xác nhận đường tích hợp trên Supabase thật và quan sát chất lượng đầu cuối cho người duyệt — **không** để kết luận cải thiện.

## 7t. Legal RAG MVP — Integration Hardening & End-to-End Readiness (offline, 2026-11-04)

**Phạm vi:** OFFLINE. Không gọi Gemini/Embedding/Supabase/Cohere, không chạy Tier 2 hay probe, không bật cờ ở đâu (`.env`, `.env.example`, CI, test đều không bật), không sửa DB/migration/schema, RRF, Top-K, Query Gate, model/pricing, `AI_PIPELINE.md`; không thêm retry, request hay ngân sách; chưa commit. **Human legal review = PENDING; G5b = BLOCKED/DEFERRED; không tuyên bố FULL PASS.**

### 1. Bằng chứng live đã có (technical integration evidence, case synthetic) — đối chiếu artifact `…T004821Z_e3ae9ca5`
Cờ ON: `lexical_query_override = true`; dense 40 / lexical 16 / fused 53; Điều 328: dense hạng 10, lexical hạng 1, fused hạng 2; 5 context mở rộng, 2 tham chiếu gửi Gemini; 2 AI risk được nhận; 1 `legal_observation` (cờ `LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW`); `validated_evidence_count = 0` ở mọi lần thử; `invariants_ok = true`; 6 request Gemini-side, 4 phương thức repository (`preflight`, `search`, `lexical_search`, `load_evidence`). Đây **không** phải đánh giá pháp lý; semantic query khác nhau giữa các lượt nên không dùng để khẳng định cải thiện định lượng.

### 2. Bản đồ runtime thực tế (đọc mã + grep, VERIFIED OFFLINE)
| Component | Caller thực tế | Trạng thái | Bằng chứng | Hành động cần |
|---|---|---|---|---|
| `POST /api/v1/contracts` (upload) | HTTP client | Có, chạy | `app/api/v1/endpoints/contracts.py`; chỉ tạo hợp đồng + lưu file | — |
| `POST /contracts/{id}/reviews`, `GET /reviews/{id}` | — | **CHƯA CÓ** | không route nào trong `app/api/v1/router.py` (chỉ `rooms`, `contracts`); `API_CONTRACT.md` ghi "chưa triển khai" | **Blocker**: cần endpoint + job/worker + lưu trữ + kiểm owner — thay đổi lớn, chỉ ghi đề xuất |
| `ExtractionService.extract_and_persist` (OCR) | `MvpContractReviewService.review_saved_contract` | Có mã; không route nào gọi | `app/services/extractions.py` | OCR live chưa kiểm (UNVERIFIED) |
| `MvpContractReviewService` | chỉ **script** (`phase3_live`, `run_ai_engine_live_mvp`, `run_multipage_ai_engine_e2e`, `risk_heldout_v2`) và test | Không có caller trong ứng dụng | grep `MvpContractReviewService` | nối vào endpoint review (chưa có) |
| `build_mvp_contract_review_service` (factory) | **không caller production**; nay có test | Có; **đã inject builder theo cờ** | `mvp_contract_review.py` | chốt chính sách mặc định (xem 7.2) |
| `LegalLexicalQueryBuilder` | factory (cờ), `Pipeline.service` của runner (cờ) | Nối, mặc định OFF | `lexical_builder_from_env()` | — |
| Query Gate / Source Checking / P1 / validator | bên trong `review_clauses*` | Không có đường vòng | `_retrieve_query` chỉ nhận query đã qua gate; test | — |
| Namespace | tham số của factory | **Không** ràng buộc hash manifest đã duyệt ở runtime ứng dụng (runner thì có `verify_namespace`); SQL của RPC kiểm payload namespace | `build_mvp_contract_review_service(namespace)` | gắn namespace đã duyệt từ cấu hình đã kiểm hash |
| Response `legal_status`, span, hash | DTO `MvpContractRiskReport` | Literal chưa xác minh trong DTO; span/hash giữ nguyên | `schemas/mvp_contract_review.py`; test | — |

### 3. Tích hợp cờ (thay đổi production tối thiểu)
- `build_mvp_contract_review_service(..., lexical_query_builder=<từ cờ>)`: mặc định lấy `lexical_builder_from_env()` (`None` khi cờ tắt); truyền `None` tường minh luôn tắt; truyền builder tường minh dùng builder đó. Dùng lại tham số `lexical_query_builder` của `MvpContractReviewService`; không tạo factory hay client mới.
- Cờ `LEGAL_RAG_SOURCE_GROUNDED_LEXICAL_ENABLED` mặc định false; chỉ `1/true/yes/on` bật; test kiểm không bật ngầm (xóa biến → OFF; `.env.example` không chứa `…=true`). **Không bật ở `.env`.**
- Cờ OFF: `retrieve(query)` không đối số phụ, số request/thứ tự không đổi (so sánh đếm Gemini/embedding/RPC OFF vs ON bằng nhau trong cả 5 loại điều khoản).

### 4. Kiểm thử tích hợp end-to-end OFFLINE (pipeline thật, provider giả)
`app/tests/ai/legal_rag_world.py` + `test_legal_rag_mvp_integration.py` (22 test). **Thật:** parser/chunker/activation/embedding-input Markdown, `HybridRetrievalService` (fusion, mở rộng cha, kiểm nguồn thật), adapter Gemini query/reasoning, Query Gate, xếp hạng/chọn tham chiếu, validator, báo cáo, bất biến `assert_closed_vocabulary`/`assert_reference_provenance`. **Giả:** Supabase repository, provider embedding, SDK Gemini. Corpus pháp luật **tổng hợp** (không phải luật thật).
Bao phủ: A điều khoản hoàn cọc P3-C05; B bồi thường; C chấm dứt; D sửa chữa; E tiền điện/nước (mỗi loại chạy OFF và ON, lexical OFF = câu hỏi, ON = cụm ngắn từ điều khoản); F điều khoản trung tính (không retrieval); G không có tham chiếu phù hợp; H lexical rỗng; I lỗi Supabase / timeout embedding / lỗi lexical (một lần thử, không retry); J lỗi sinh query; K lỗi chọn rủi ro (deterministic fallback); L hợp đồng 3 điều khoản; M phủ định và ngoại lệ; N điều khoản qua 2 trang (nối ở dấu phẩy + chữ thường, span hai trang); O OFF so với ON; ranh giới dịch vụ `review_saved_contract`; factory theo cờ; ngân sách (1 embedding, `search` 40, `lexical_search` 40, `load_evidence` 5, k = 60).
**OCR:** dùng kết quả trích xuất dạng digital-text tại ranh giới; **OCR live integration = UNVERIFIED**, không gọi là OCR end-to-end.
**API HTTP:** không có endpoint review nên **không** có test "API response"; ranh giới được kiểm là service (`review_saved_contract`/`review_clauses`).

### 5. An toàn nguồn và pháp lý (đã kiểm bằng test)
- Mọi `reference_contexts`: `legal_status` = "Chưa xác minh hiệu lực pháp lý và phạm vi áp dụng.", excerpt là chuỗi **nguyên văn** trong văn bản nguồn lưu trữ, `chunk_id` thuộc namespace; mọi mục có `legal_references == []` (không có ValidatedEvidence).
- Không có `legal_observation` nếu không có reference đã source-check; observation chỉ gồm câu cố định "…chưa xác minh hiệu lực và phạm vi áp dụng", `basis = source_checked_reference`, kèm cờ `LEGAL_OBSERVATION_REQUIRES_HUMAN_REVIEW`; `legal_context_explanation` ghi "Chưa có kết luận về tính hợp pháp".
- Trường hợp điều khoản thuê phòng cá nhân + điều khoản "nhà ở xã hội" bị retrieve và trích: hệ thống **không** lọc/loại theo heuristic, nhưng cũng **không** coi là căn cứ: vẫn chưa xác minh + cần human review. **Giới hạn trình bày (không sửa DTO):** `reference_contexts` chỉ có `document_id`/hash/span/excerpt, không có số điều hay tên văn bản, nên người đọc khó nhận ra chế độ áp dụng khác nhau → đề xuất (chưa làm) thêm nhãn điều/khoản và tên văn bản từ metadata đã lưu vào phần hiển thị, tương thích ngược.
- Không có quy tắc ưu tiên Điều 328: chọn tham chiếu theo query/điều khoản (test điều khoản điện/nước không nhận đoạn "đặt cọc" dù Điều đặt cọc đứng đầu dense).
- Không lộ khóa: báo cáo và prompt không chứa khóa; lỗi nhà cung cấp không đưa thông điệp vào báo cáo.

### 6. Lỗi và dự phòng (hành vi thực tế, đã test)
| Sự cố | Kết quả |
|---|---|
| Lỗi Supabase `search` / lexical, timeout embedding | cờ `RETRIEVAL_SERVICE_UNAVAILABLE`, review theo hợp đồng vẫn có rủi ro, 0 tham chiếu, đúng 1 lần thử |
| Lexical rỗng | chỉ còn dense, tham chiếu vẫn có |
| Không có tham chiếu phù hợp | `no_validated_reference`, 0 observation, review hợp đồng giữ nguyên |
| Lỗi sinh query | `QUERY_GENERATION_FAILED`, không retrieval, review vẫn có |
| Lỗi chọn rủi ro | `deterministic_fallback`, `screening incomplete`, không observation |
| Điều khoản trung tính / Query Gate chặn hết | không retrieval, không tham chiếu |
| Chuỗi điều khoản không liên tục | `CLAUSE_NUMBER_SEQUENCE_REVIEW` → chặn suy luận (fail-closed) |
| Nối trang không an toàn | `CLAUSE_CONTINUATION_UNRESOLVED` (fail-closed); chỉ nối khi trang trước kết thúc bằng dấu phẩy/hai chấm… và trang sau bắt đầu chữ thường/từ nối |
Không thêm retry, ngân sách hay API call. Chưa test được: rate limit thật của nhà cung cấp, namespace không hỗ trợ ở runtime ứng dụng (factory không kiểm), ngân sách retrieval cạn (có test ở runner trước đó), độ trễ thật (không tạo số liệu giả).

### 7. Blocker và rủi ro còn lại
1. **Không có endpoint review/job/lưu trữ** (blocker cho "API response"): chỉ ghi đề xuất.
2. **Mặc định của factory khác runner:** `SupabaseLegalVectorRepository(client)` mặc định retry tối đa 3 lần và `max_retrieval_queries_per_clause` mặc định 3 (runner dùng 1 và 1 lần thử). Chưa đổi (đổi là quyết định chính sách/ngân sách); cần chốt trước khi dùng cho người dùng thật.
3. **Namespace ở runtime ứng dụng** không bị buộc vào hash manifest đã duyệt.
4. **OCR live** chưa kiểm cùng pipeline.
5. **Rate limit review** chưa có chính sách (AGENTS).
6. Chất lượng/áp dụng pháp lý: chưa có reviewer; nhãn UNREVIEWED; không có Recall/MRR/nDCG.
7. Hiển thị tham chiếu thiếu số điều/tên văn bản (mục 5).

### 8. Trạng thái và checklist
- **TECHNICAL_INTEGRATION_VERIFIED (phạm vi dịch vụ, offline + 1 lượt live synthetic):** có.
- **LEGAL_QUALITY_PENDING_REVIEW:** đúng; G5b BLOCKED/DEFERRED; không tính chỉ số.
- **PRODUCTION_READINESS_NOT_VERIFIED:** đúng (không có endpoint, rate limit, OCR live, tải, bảo mật triển khai).
| Tiêu chí | Bằng chứng | Kết quả | Hành động còn lại |
|---|---|---|---|
| Cờ OFF giữ nguyên hành vi | test OFF vs ON, product suite | PASS | — |
| Cờ ON: dense nguyên query, lexical cụm riêng, fallback | test + lượt live synthetic | PASS | — |
| Provenance/Source-Checked/không ValidatedEvidence | test + invariants | PASS | — |
| Fallback khi retrieval/Gemini lỗi | test | PASS | — |
| Không tăng request/Top-K/RRF | test | PASS | — |
| Dịch vụ được dựng đúng qua factory theo cờ | test factory | PASS | chốt mặc định retry/cap |
| Endpoint HTTP review chạy được | không có | **FAIL (chưa triển khai)** | thiết kế + triển khai (cần phê duyệt riêng) |
| OCR live → review | chưa chạy | PENDING | smoke có ngân sách |
| Namespace đã duyệt ràng buộc ở runtime | chưa | PENDING | cấu hình có kiểm hash |
| Chất lượng/áp dụng pháp lý | reviewer chưa duyệt | PENDING | human legal review |
**Điều kiện để gọi "Legal RAG MVP technically ready":** (a) có endpoint review + job/lưu trữ + kiểm owner theo `API_CONTRACT`; (b) factory/cấu hình đặt chính sách retry, số query/điều khoản, ngân sách đã duyệt; (c) namespace bị buộc vào cấu hình đã kiểm hash; (d) một lượt live end-to-end qua đường ứng dụng (kể cả OCR) đạt bất biến; (e) chính sách rate limit review. Hiện tại **chưa đạt (a)–(e)** nên chưa tuyên bố "technically ready"; chỉ "service layer technically integrated".

### 9. Phép kiểm live end-to-end nhỏ nhất đề xuất (CHƯA chạy; cần duyệt riêng)
**Một lượt đi qua factory ứng dụng** (không qua runner) cho điều khoản P3-C05 (digital-text, không OCR), cờ ON, namespace từ manifest đã kiểm hash, với `lexical_query_builder` từ cờ. Trước khi chạy cần một thay đổi nhỏ có phê duyệt: cho phép factory nhận `max_attempts` của repository và `max_retrieval_queries_per_clause` (mặc định hiện tại 3 và 3 sẽ làm ngân sách xấu nhất lớn hơn). Với 1 điều khoản, 1 query, 1 lần thử: tối đa 2 request sinh query + 2 embedding + 2–3 request chọn rủi ro (≈ 7 request Gemini-side), 3 RPC (`search`, `lexical_search`, `load_evidence`), 0 ghi. Điều kiện dừng: bất kỳ ngoại lệ nhà cung cấp/DB, HTTP 401/403/429, vượt số request/RPC trên, bất biến báo cáo vi phạm, hoặc xuất hiện `ValidatedEvidence`/observation không có tham chiếu → dừng và không chạy lại tự động. Đầu ra: cùng bộ trường telemetry 7p/7s; không đánh giá chất lượng.

## 8. Quality gate (offline)

| Nhóm | Kết quả |
|---|---|
| Ghép câu dẫn (24), xếp hạng tham chiếu (16), runner (80), định danh pháp lý (32) | 152 passed (gồm 1 test đọc manifest thật chỉ-đọc; tự bỏ qua nếu thiếu file) |
| Product suite (bỏ file legacy) | **PASS:** 1709 passed, 20 skipped, 0 failed (sau mục 7t; 1531 trước mục 7m) |
| Legacy diagnostics | **FAIL có chủ đích:** 3 failed, 7 passed (hash `d0c6f5b4…` không đổi) |
| Toàn bộ | 3 failed, 1716 passed, 20 skipped (= product + legacy); regression mới: **không** |
| Ruff, `pip check`, `git diff --check` | PASS |

So với checkpoint Phase 2 (1379 product passed): +187 test mới (80 runner + 32 định danh + 16 xếp hạng tham chiếu + 24 ghép câu dẫn + 14 prompt + 21 telemetry).

## 9. Hạn chế

Live đã chạy ở Tier 1 (3 lượt, 1 case) và Tier 2 (5 lượt, case P3-C05; mục 7g–7q); Tier 3 chưa chạy; synthetic AI viết; không held-out; không có người duyệt; giá do chủ dự án xác nhận nhưng chỉ là dự báo (không phải trần hóa đơn); không có trần tích lũy qua nhiều lượt; RPM/TPM chưa biết; corpus trong DB đã có chunk (bằng chứng retrieval live ở Tier 2, mục 7h/7l) nhưng chất lượng và hiệu lực pháp lý chưa được duyệt; ổn định không thể suy ra từ vài smoke test; Tier 3 chưa có runner; tích hợp worker/frontend thuộc Phase 4.
