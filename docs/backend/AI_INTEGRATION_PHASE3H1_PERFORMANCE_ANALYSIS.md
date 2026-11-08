# AI × Backend — Phase III-H1: xác minh III-G và phân tích hiệu năng

Ngày 2026-11-04. Nhánh `feat/ai-legal-rag-integration`, HEAD `9908543` (mọi thay đổi III-A…H1 chưa commit).
Không gọi Gemini/Supabase, không chạy SQL/migration, không đổi timeout/lease/budget production, không thêm cache, không đụng AI core, `.mcp.json`.
Trạng thái: **phân tích hoàn tất ở mức offline; số liệu "thật" về latency vẫn chưa biết.**

Nhãn: **[ĐO-FAKE]** đo bằng fake có độ trễ kiểm soát (chỉ phản ánh cấu trúc code) · **[CODE]** đọc từ mã/cấu hình · **[CHƯA BIẾT]** cần Gemini/Supabase thật.

## 1. Kết quả hồi quy cuối III-G
Môi trường ACL đúng (`run_suite.py current hardened`), trên mã cuối:
- Full suite: **3 failed, 3105 passed, 20 skipped** (1041 s). 3 lỗi = đúng 3 case legacy `test_legal_reasoning_risk_heldout::test_heldout_unfaithful_proposals_are_rejected` (không sửa). Lỗi thứ 4 của lần trước (chú thích `.env.example`) đã hết.
- Phân loại: legacy 3 · regression mới 0 · lỗi môi trường 0.
- Lưu ý: suite chạy khi `test_real_legal_rag_performance.py` có 8 test; sau đó thêm 2 test (embedding pacing đã chạy riêng, và kịch bản ngân sách khan hiếm). Chạy riêng file này: **10 passed**. Không cộng gộp thành một con số suite.
- `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py`: sạch · `compileall`: rc 0 · `pip check`: không lỗi · `git diff --check`: sạch.

## 2. Latency budget (từng stage)
| Stage | Giới hạn cấu hình [CODE] | Đo fake [ĐO-FAKE] | Xấu nhất theo lý thuyết | Latency thật |
|---|---|---|---|---|
| Khởi động child (claim, journal, tải file, spawn, import, isolate) | tính vào 60 s của attempt (deadline tính trước khi spawn) | **~3,4–3,6 s** trước khi code child chạy; child thứ hai ~2,5–2,6 s | — | CHƯA BIẾT trên máy deploy |
| OCR Gemini | timeout 30 s × 3 lần + backoff 0,5–8 s | 1 lần/review, cache sau đó | ~90 s+ > 60 s attempt | CHƯA BIẾT |
| Tách điều khoản | CPU | không đáng kể | — | — |
| Sinh truy vấn (mỗi clause) | timeout 30 s × 2 lần, backoff 0,5–2 s; có đếm token | 1 lần/clause (tuần tự) | ~60 s+/clause | CHƯA BIẾT |
| Embedding (mỗi truy vấn) | timeout 30 s × 3; **`min_request_interval` 1,0 s giữa mọi request**; mỗi truy vấn = count_tokens + embed = 2 request | test pacing: 5 truy vấn → 10 request → **9,0 s chờ** | sàn ≈ (2Q−1)·1 s: **Q=30 ⇒ ≥59 s chỉ để chờ** | CHƯA BIẾT |
| Hybrid retrieval | 10 s/lần đọc (parent chờ); 3 lần đọc/truy vấn; tổng ≤180/review | 3 lần đọc/truy vấn, tuần tự | 10 s × số lần đọc; RPC treo không hủy được (≤4 thread bỏ rơi) | CHƯA BIẾT |
| Risk Selection | timeout 30 s, không retry; 2 request/clause; ngân sách 60 request | 1 lần/clause (tuần tự) | 60 s/clause | CHƯA BIẾT |
| Report Bridge + validate backend | CPU | ~2,0 s sau child cuối (validate + finish + release) | — | — |
| Attempt AI | `ai_timeout_seconds`=60 | — | child bị terminate khi hết | — |
| Deadline session | `2·60+10`=130 s, cleanup 10 ⇒ cửa sổ làm việc 120 s cho 2 attempt | — | — | — |
| Lease job | 180 s (≥ 2·60+60) | — | dư ~50 s trừ download + finish | — |
| Retry job | `max_attempts`=3, delay `min(60, 2^n)` | — | tới 3 job × 2 pass = 6 pass pipeline | — |

## 3. Benchmark fake (mỗi dòng = một lần chạy thật qua ContractWorker + spawn)
Delay giả: OCR 0,3 · query 0,1 · embed 0,05 · reason 0,1 · mỗi lần đọc DB 0,03 s (trừ khi ghi khác).

| Kịch bản | Wall | Trong child | Kết quả |
|---|---|---|---|
| 2 điều khoản | 6,5 s | 1,2 s | completed, 6 lần đọc |
| 20 điều khoản (MAX_CLAUSES) | 13,3 s | 7,9 s | completed, 20 finding, 60 lần đọc; thời gian ≥ **tổng** delay ⇒ **tuần tự** |
| 4 điều khoản, DB 0,5 s/lần | 11,8 s | 6,2 s | 12 lần đọc × 0,5 s cộng dồn |
| OCR lỗi tạm thời | 6,0 s | 0,3 s | `retry_review_job` (PIPELINE_ERROR), không report |
| Hết deadline (attempt 4 s, lease 68) | 7,0 s | — | child bị terminate, retry LLM_TIMEOUT, không report |

Pipeline **tuần tự theo clause**: thời gian ≈ khởi động + OCR + Σclause(query + embed×q + 3×DB×q + reason). Không có song song hóa.
Không đo được: retry bên trong GeminiRuntime (fake thay provider) — chỉ có số theo cấu hình ở §2.

## 4. Audit regeneration (2 child thật)
Kích hoạt bằng cách làm hỏng riêng candidate lần 1 SAU khi pipeline thật chạy xong, vì Report Bridge luôn tạo candidate hợp lệ nên đường này không tự xảy ra.

| Câu hỏi | Kết quả [ĐO-FAKE] |
|---|---|
| OCR cache dùng lại? | **Có**: OCR 1 lần tổng cộng, child 2 không gọi OCR |
| Query/embedding/reasoner chạy lại? | **Có, y hệt lần 1** (3/3/3 với 3 clause; 15/30/15 với 15 clause × 2 truy vấn). Không có cache |
| Retrieval chạy lại? | **Có**: lần 2 đọc đúng bằng lần 1 (9 + 9; 90 + 90) |
| Budget dùng chung được bảo toàn? | **Có**: 1 broker cho cả 2 child, tổng đọc = lần 1 + lần 2; không reset |
| Gọi provider trùng? | Có theo thiết kế (không cache): chi phí Gemini ~gấp đôi (trừ OCR) |
| Provenance / lease / deadline | token lease nhất quán ở mọi RPC; đúng 1 `finish_review_job`; cùng ReviewDeadline cho cả hai child |
| Lỗi thật? | **Không phát hiện lỗi làm hỏng provenance hay lease.** Các phát hiện thiết kế ở dưới |

Phát hiện thiết kế:
1. 15 clause × 2 truy vấn (30 truy vấn, mức tối đa) + regeneration dùng **đúng 180/180** (60/60/60), không còn dư địa. Mọi lần chạy fake **không có rewrite** (3 đọc/truy vấn). Theo code mỗi truy vấn được rewrite tối đa 1 lần ⇒ xấu nhất 6 đọc/truy vấn ⇒ **một pass đơn lẻ có thể dùng hết 180**. Tần suất rewrite thật: [CHƯA BIẾT].
2. Khi ngân sách khan hiếm (policy thử nghiệm 45/45/45, tổng 135, chỉ trong test; production không đổi), pass 2 chỉ đọc được 45 lần và **vẫn trả `completed` với 15 finding**: mất độ phủ retrieval mà không có tín hiệu degraded. Hiện hệ quả nhỏ vì finding vốn `UNVERIFIED_BASIS` và không có citation, nhưng sẽ quan trọng khi bật citation thật.
3. Sau một lần đọc DB treo, retrieval của **cả session bị đóng** (`_RetrievalSession.serve`), nên child regeneration không có retrieval. [CODE, chưa đo riêng]
4. Regeneration không lặp OCR, nhưng **retry job** (timeout/lỗi tạm thời) tạo workspace mới ⇒ chạy lại **cả OCR**. [CODE]

## 5. Phân tích retrieval budget
- `for_mvp_review`: search/lexical/evidence mỗi nhánh 60, tổng 180; tối đa 30 truy vấn.
- Đo: 3 đọc/truy vấn (dense + lexical + evidence) ⇒ ≤90/pass, 2 pass vừa khít 180.
- Chưa đo: rewrite. Cạn ngân sách ⇒ `RETRIEVAL_BUDGET_EXCEEDED`; kết quả cuối quan sát được vẫn `completed` (mục 4.2).

## 6. Bottleneck đã xác minh
1. **Embedding pacing ≥ 1 s/request, 2 request/truy vấn**: sàn ≥59 s cho 30 truy vấn, một mình đã chạm deadline 60 s (đo pacing offline bằng client và sleep giả, không mạng).
2. **Pipeline tuần tự theo clause** (đo).
3. **Khởi động child ~3,5 s** tính vào 60 s (đo trên máy dev Windows; máy deploy chưa biết).
4. Timeout provider (30 s) **không co theo deadline còn lại**; chỉ bị cắt bằng terminate child. [CODE]
5. Regeneration nhân đôi chi phí Gemini (trừ OCR) và ngân sách đọc (đo).
6. Deadline 60 s **không khả thi cho review nhiều truy vấn**; chỉ hợp lý với vài truy vấn. Suy ra từ (1)–(3) và giới hạn lý thuyết, **không** từ đo Gemini thật.

## 7. Tối ưu đề xuất (ưu tiên giảm dần; không áp dụng)
| # | Đề xuất | Lợi | Rủi ro |
|---|---|---|---|
| P0 | Chốt deadline thực tế (§8) hoặc tách pipeline thành giai đoạn có deadline riêng | Hết timeout hệ thống | Đổi lease; ràng buộc `lease ≥ 2·ai+60` |
| P0 | Giảm request embedding/truy vấn (bỏ `count_tokens` riêng hoặc batch) hoặc chỉnh `min_request_interval` theo hạn mức thật | Hạ sàn ~59 s | Chạm provider/AI core, cần owner AI; vượt quota |
| P1 | Cache retrieval/embedding **per-review ở parent**, khóa `(namespace, query)`, hủy khi review kết thúc | Regeneration không tốn thêm đọc/embedding | Đổi ngữ nghĩa budget; chỉ parent được giữ cache |
| P1 | Báo "retrieval bị đói ngân sách" thành limitation/degraded | Không mất độ phủ âm thầm | Đổi quy tắc quality (nợ `input_quality`) |
| P2 | Song song hóa clause có giới hạn | Giảm wall-clock | Chạm AI core, rate limit Gemini |
| P2 | Tái sử dụng kết quả an toàn của pass 1 | Giảm chi phí | Logic mới, rủi ro đúng-sai |
| P3 | Giữ nguyên | Không rủi ro mới | Mọi vấn đề trên còn nguyên |

Phương án regeneration: *giữ nguyên* (an toàn, đắt, có thể đói budget) · *cache per-review ở parent* (khuyến nghị sau khi có số đo thật) · *tái sử dụng kết quả* (hiệu quả nhất, phức tạp nhất) · *đổi chiến lược*: hiện Bridge hầu như không sinh candidate lỗi, nên tần suất regenerate thật cần được đo trước.

## 8. Quyết định cần owner duyệt (đề xuất, chưa phải quyết định đã duyệt)
1. Deadline AI và lease: giữ 60/180 hay tăng. Công thức để cân nhắc: `ai_timeout ≳ khởi động ~4 s + OCR + Q·(≥2 s pacing + latency Gemini) + đọc DB`, với `lease ≥ 2·ai+60`. Con số cụ thể **phải đo bằng Gemini thật**.
2. Có giới hạn số truy vấn (hoặc số clause) cho MVP để hạ sàn pacing không.
3. Có triển khai cache per-review ở parent không, và chính sách regeneration khi budget thiếu.
4. Retrieval timeout 10 s: nhỏ hơn nhiều so với 60 s (tối đa vài lần chờ), nhưng cần `statement_timeout` DB thấp hơn; chưa biết giá trị thật.
5. Đồng thời nhiều review: mỗi review spawn 1 child (+1 khi regenerate); pacing embedding tính **theo provider/child**, nên nhiều worker song song cộng dồn quota Gemini. Khuyến nghị bảo thủ cho MVP: **1 worker, 1 review mỗi lúc** cho tới khi có số đo thật (không phải số đo).
6. Chi phí Gemini ≈ 1 OCR + Q×(sinh truy vấn 1–2 lần + 2 request embedding) + C×2 request reasoner; regeneration nhân đôi phần sau OCR; retry job nhân thêm cả OCR. Đơn giá **chưa biết**.

## 9. Cần đo bằng dịch vụ thật trước khi chốt
Latency và p95 của OCR (PDF/ảnh nhiều trang), sinh truy vấn, count_tokens, embed, reasoner; tần suất 429/retry và `Retry-After`; tần suất rewrite; thời gian RPC pgvector/lexical và `statement_timeout`; thời gian khởi động child trên máy deploy; quota/RPM Gemini; chi phí thật mỗi review; tần suất regeneration và retry job; tải đồng thời.

Blocker trước live E2E: (1) quyết định deadline/lease; (2) quyết định pacing/số truy vấn; (3) chính sách regeneration/budget; (4) xác minh namespace, `statement_timeout`, migration 0017 trên DB thật; (5) phê duyệt chạy Gemini có ngân sách; (6) CI chạy suite spawn trong ACL đúng.

## Tệp thay đổi trong H1
- `backend/app/tests/test_real_legal_rag_performance.py` (mới; 10 test đo kiểm, mọi provider là fake; ghi JSON nếu đặt `PHASE3H1_RESULTS`).
- Tài liệu này. Không sửa mã production.

## Giới hạn
Số liệu fake mô tả cấu trúc, không phải latency thật; máy dev Windows; mỗi kịch bản chạy một lần (không có thống kê); không đo: rewrite, retry bên trong GeminiRuntime, RPC treo trong regeneration, `max_concurrency`=2 của embedding.
