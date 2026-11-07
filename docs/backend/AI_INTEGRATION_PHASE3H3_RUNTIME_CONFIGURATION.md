# Phase III-H3: Runtime budget, timeout & regeneration (Real Legal RAG)

Trạng thái: **PARTIALLY COMPLETE (offline)**. Budget 100/100/100 và một candidate attempt cho Real Adapter đã triển
khai và kiểm thử offline. Timeout 200 s: đã kiểm thử ở mức cấu hình; **không đổi default production** của
`ai_timeout_seconds`/`lease_seconds` (xem mục 4 và 10). Chưa có Gemini/Supabase thật.

## 1. Audit cấu hình (code thực tế)

| Câu hỏi | Kết quả |
|---|---|
| Budget khai báo ở đâu | `RetrievalPolicy.for_mvp_review` (`legal_rag_boundary.py`); `build_retrieval_factory` dùng nó mặc định. Chỉ đường Real Legal RAG có retrieval factory; adapter khác không có broker. |
| Budget dùng ở đâu | `RetrievalBroker` (một broker/review, tạo bởi `_RetrievalSession`), dùng chung mọi child của review, **không reset**. |
| Deadline tính từ đâu | `BoundedAdapter.session`: `ReviewDeadline.start(2*ai_timeout+10, cleanup_reserve=10)` tại lúc mở session (sau claim và download), monotonic, không gia hạn lease. |
| AI timeout áp dụng | **mỗi attempt** (`remaining(cap=context.timeout_seconds)`), bị cắt thêm bởi deadline chung của review. |
| Lease có gia hạn không | Không (`review_deadlines.py`: "no lease renewal"). Lease cố định từ `claim_review_job_v2`. |
| Regeneration kích hoạt ở đâu | `_generate_validated_report` (`review_reports.py`): `range(2)`, chỉ khi `_validated_candidate` ném `ValidationError`/`InvalidCandidate`. |
| Job retry độc lập? | Có. `TimeoutError`/`TransientAIError`/`httpx.TransportError` -> `retry_review_job`; không tiêu candidate attempt. `ProvenanceError`, lỗi identity, `RuntimeError` -> `failed`, không regeneration. |
| Adapter khác phụ thuộc regeneration? | Mock/OCR/citation adapters dùng mặc định 2 attempt; giữ nguyên. |
| Ràng buộc cấu hình | `ReviewSettings`: `lease >= 2*ai_timeout + 60`, `lease <= 3600`, `retrieval_timeout < ai_timeout`. |

Phát hiện quan trọng: `ServiceCandidateGenerator.__call__` **bỏ qua** cờ `regeneration`. Lần regeneration của Real
Adapter là một lần chạy lại y hệt (query generation, embedding, retrieval, risk selection), không có phản hồi lỗi
hay chế độ chặt hơn.

## 2. File thay đổi

| File | Thay đổi |
|---|---|
| `integrations/ai/legal_rag_boundary.py` | Hằng `MVP_READS_PER_KIND = 100`; `for_mvp_review` -> 100/100/100, `max_total=300`. |
| `integrations/ai/real_legal_rag_adapter.py` | `RealLegalRagAIAdapter(candidate_attempts=1)` (chỉ nhận 1 hoặc 2). |
| `services/review_reports.py` | `candidate_attempts` (mặc định 2) cho `generate_validated_report` / `_generate_validated_report`. |
| `workers/contracts.py` | Worker đọc `getattr(adapter, "candidate_attempts", 2)` và truyền xuống. |
| `tests/test_real_legal_rag_runtime_config.py` (mới) | 22 test H3. |
| `tests/test_real_legal_rag_performance.py` | Harness: `invalidate_always`, `candidate_attempts` (mặc định 2 để giữ số đo H1/H2), log `timeout`. |
| `tests/...` (H1/H2) | Cập nhật kỳ vọng budget cũ (xem mục 8). |

Không sửa: AI core, `AI_PIPELINE.md`, migrations, public schema, `ReviewSettings` defaults, Gemini/Supabase timeout,
pacing, retry policy.

## 3. Budget trước / sau

| | Trước | Sau |
|---|---:|---:|
| Dense search | 60 | 100 |
| Lexical search | 60 | 100 |
| Evidence loading | 60 | 100 |
| Exact lookup | 60 (không dùng) | 100 (không dùng, chỉ tính vào tổng) |
| Tổng | 180 | 300 |

Một lượt đầy đủ tối đa `30 truy vấn x 2 (rewrite) = 60` mỗi loại (đo bằng test worst-case). Một attempt luôn vừa
với dư 40. `MAX_QUERIES_TOTAL = 30` giữ nguyên; `for_queries` giữ nguyên.

## 4. Timeout và lease

- Một attempt: `min(ai_timeout, deadline còn lại)`. Deadline chung của review: `2*ai + 10`.
- Với `ai_timeout = 200`: deadline review = 410 s; ràng buộc cấu hình bắt `lease >= 460`.
- Khoảng còn lại trong lease (460 - 410 = 50 s) phải bao gồm claim -> download Storage -> validation -> persist
  `finish_review_job` -> cleanup. **50 s là tối thiểu, chưa có số đo thật** của download/finish trên Supabase.
- Đề xuất (chưa áp dụng): `REVIEW_AI_TIMEOUT_SECONDS=200`, `REVIEW_LEASE_SECONDS=600` (<= 3600). Vì Real Adapter chỉ
  còn một attempt, thời gian làm việc thực tế <= 200 s + overhead; 600 dư ~190 s so với deadline 410.
- **Không đổi default** (`60/180`): cấu hình này dùng chung mọi adapter và chưa có số đo thật; đổi chỉ qua env.
- Phân biệt: attempt timeout (200), review deadline (410, chung mọi child), job retry (`retry_review_job`, delay <= 60 s,
  lease mới do `claim_review_job_v2`).
- Không timeout vô hạn; hard timeout và terminate child giữ nguyên (test `hung_attempt`).

## 5. Quyết định regeneration

**Quyết định: Real Adapter dùng 1 candidate attempt; adapter khác giữ 2.** Cơ chế: thuộc tính `candidate_attempts` do
adapter khai báo; worker đọc; không sửa AI core.

| Loại lỗi | Có vào regeneration? | Regeneration có sửa được? |
|---|---|---|
| Cấu trúc (`ValidationError` candidate) | Có | Hầu như không: bridge dựng candidate từ model có kiểu, đã giới hạn `MAX_FINDINGS`; chạy lại cùng đầu vào cho cùng kết quả. |
| Policy (`CandidatePolicyViolation`) | Có | Chỉ khi Gemini chọn quote khác. Phần lớn xác định theo văn bản hợp đồng; false positive (vd H2 `RETRIEVAL_DATA_INVALID`) lặp lại 100%. |
| Identity (contract_id lệch) | Không (ValueError -> failed) | Không áp dụng. |
| Provenance (`ProvenanceError`) | Không (-> failed) | Không áp dụng. |
| Provider tạm thời | Không (-> job retry) | Job retry xử lý; độc lập. |

Chi phí khi giữ regeneration: chạy lại cả pipeline, tăng latency và chi phí Gemini, và tiêu cùng budget retrieval.

**Điều chưa chứng minh được:** có một lớp lỗi nhỏ (Gemini chọn quote vi phạm policy) mà lần chạy lại có thể sửa. Bỏ
regeneration biến lớp này thành `failed / SCHEMA_VALIDATION_FAILED` thay vì có thể cứu được. Đây là đánh đổi chủ động,
không phải blocker; owner duyệt (mục 11).

Kết quả vẫn trung thực: lỗi -> `failed`, không có report, không `completed`/`needs_attention` giả.

## 6. Xử lý lỗi

| Tình huống | Kết quả (test) |
|---|---|
| Hết budget retrieval | `needs_attention`, giữ finding, đếm điều khoản thiếu (H2 giữ nguyên) |
| Retrieval rỗng | `completed` |
| Candidate không hợp lệ (Real) | 1 child, `failed`/`SCHEMA_VALIDATION_FAILED`, không report |
| Candidate không hợp lệ (legacy 2 attempt) | 2 child, `failed` |
| Provider tạm thời | `retry_review_job`, không report |
| Attempt treo | child bị terminate, `retry` `LLM_TIMEOUT`, không report, không child sót |
| Mất lease | không ghi report (test E2E hiện có) |

## 7. Bất biến an toàn (giữ nguyên)

Namespace được duyệt; provenance ACK; `require_fence`; lease token trên mọi RPC; child không có credential; deadline
chung; budget không reset; log không chứa nội dung hợp đồng/secret.

## 8. Bằng chứng RED / GREEN

- RED: file mới chạy trước khi sửa production: **18 failed, 4 passed** (thiếu `candidate_attempts`, policy 60/180).
- GREEN sau sửa: 21 passed + 1 lỗi test-side (retrieval timeout 5.0 >= attempt 2 s) đã sửa -> 22 passed.
- Test H1/H2 cập nhật cho ngân sách mới: `test_parent_retrieval` và `test_legal_rag_retrieval_boundary` (kỳ vọng 180 -> 300 / 60 -> 100); đổi tên test H2 cho đúng ngữ nghĩa (180 đọc nay nằm trong 300, không còn "vừa đủ").

## 9. Regression

Full suite (hardened ACL, 1 lần ở cuối phase): **4 failed, 3137 passed, 20 skipped** trong 1200 s. 3 lỗi là legacy `test_heldout_unfaithful_proposals_are_rejected`; lỗi thứ 4 là `test_mvp_review_budget_matches_the_ai_flow_and_covers_rewrites` (kỳ vọng budget cũ 60/180), đã cập nhật sang 100/300 và chạy lại file đó: pass. Full suite KHÔNG chạy lại sau sửa này (chỉ file bị ảnh hưởng), nên kết quả full suite mong đợi là 3 failed / 3138 passed / 20 skipped nhưng chưa được đo.

Targeted trước đó: 17 file liên quan (config, safety, performance, E2E, adapter, IPC, parent retrieval, worker, deadlines, trust, provenance, child authority, bridge, models, resolver, OCR, citation): 565 passed, 1 failed (`test_parent_retrieval`, đã sửa). Ruff sạch, compileall rc 0, pip check sạch, `git diff --check` không lỗi (chỉ cảnh báo LF/CRLF có sẵn). Baseline trước H3: 3 failed / 3116 passed / 20 skipped.

## 10. Blocker / rủi ro còn lại

- Lease/AI timeout: chưa có số đo download + `finish_review_job` thật -> không đổi default; cần đo trên Supabase thật.
- 200 s chỉ kiểm thử bằng cấu hình và deadline mô phỏng (clock), không ngủ 200 s.
- Chưa có Gemini/Supabase thật: tốc độ, chi phí và tỉ lệ hết budget thực chưa biết.
- Pacing embedding (1 s/request) vẫn là sàn độ trễ (H1); không đổi.
- AI core vẫn không phân biệt hết budget với dịch vụ lỗi (H2); `screening_status` từng điều khoản không đổi.
- Hai nhánh (provenance bị từ chối, broker đóng) vẫn chỉ suy luận từ code.

## 11. Quyết định cần owner duyệt

1. Chấp nhận Real Adapter 1 attempt (lớp lỗi quote vi phạm policy không còn được thử lại).
2. Giá trị `REVIEW_AI_TIMEOUT_SECONDS` / `REVIEW_LEASE_SECONDS` khi bật worker (đề xuất 200/600 sau khi đo thật).
3. Có giữ budget 300 sau khi có số đo thật, hay hạ xuống (một lượt tối đa dùng 60 mỗi loại).

## 12. Phase đề xuất tiếp theo

H4: đo thật (ngoài phạm vi offline) download/finish/Gemini để chốt lease và timeout; hoặc quyết định cache/parallelization
nếu latency còn là vấn đề. Không bắt đầu khi chưa được duyệt.
