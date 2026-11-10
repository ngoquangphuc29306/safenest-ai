# Cloud-4H.2 — Tách bucket `countTokens` khỏi quota inference (2026-11-10)

**Kết luận: `CLOUD_4H2_OFFLINE_READY`.** Chỉ kiểm thử offline (fake provider, đồng hồ ảo). Không gọi Gemini, không chạy worker, không tạo contract/review, không migration/RLS, không sửa corpus/`independent_citation_eligible`/model/`backend/.env`, không commit/push.

## 1. Nguyên nhân gốc
`GeminiRuntime` chọn limiter **chỉ theo model ID**. Mọi lời gọi qua `runtime.request` — kể cả `models.count_tokens` — dùng chung một cửa sổ RPM/TPM của model:
- Mỗi điều khoản tốn 2 slot RPM (1 đếm token + 1 sinh) nên 8 điều khoản = 16 slot, cộng OCR 2 = 18 > 15 RPM.
- `count_tokens` còn giữ chỗ TPM bằng ước lượng byte/4, sau đó `generate_content` giữ chỗ lại input thật + output ⇒ input bị tính hai lần.

Đã xác minh trong SDK cài đặt (`google-genai` 2.33.0, `models.py`): `count_tokens` → `{model}:countTokens`; `generate_content` → `{model}:generateContent`; `embed_content` → `{model}:embedContent`/`batchEmbedContents`. Không có lời gọi đếm token nào đi qua `generateContent`.
**Chưa tự kiểm chứng:** việc `countTokens` không tiêu thụ RPM/TPM/RPD inference là theo ba nguồn chủ dự án cung cấp; không có cách kiểm tra offline.

## 2. Tệp đã sửa (Cloud-4H.2)
| Tệp | Thay đổi |
|---|---|
| `integrations/ai/runtime.py` | Tham số `endpoint` (`generate_content` mặc định / `embed_content` / `count_tokens`); bucket `"{model}:count_tokens"` riêng, không giữ chỗ TPM; `count_tokens_rpm` (env `GEMINI_RUNTIME_COUNT_TOKENS_RPM`, mặc định 60); nhãn lạ ⇒ `ValueError`; `RequestEvent` thêm `endpoint`, `quota_bucket`, `rpm_limit`, `tpm_limit` |
| `gemini_legal_queries.py`, `gemini_legal_reasoning.py`, `gemini_semantic_query_planner*.py`, `gemini_embedding.py` | Gắn `endpoint="count_tokens"` cho 5 điểm gọi đếm token; embedding gắn `embed_content` |
| `integrations/ai/telemetry.py` | Cho phép và ghi 4 trường mới |
| `integrations/ai/child_config.py`, `workers/ai_child_entrypoint.py` | `runtime.count_tokens_rpm` vào snapshot cha/con; chuyển biến env mới sang child |
| `backend/.env.example` | Biến mới + ví dụ giới hạn embedding |
| `tests/ai/test_cloud4h2_rate_limiter.py` (mới), `tests/test_query_generation_concurrency.py` | 15 test mới; 1 test cũ tách đếm theo bucket |

Không đổi: screening budget 24, số request, retry policy, semaphore (≤ 2/model, dùng chung cho đếm và sinh), guardrail, Coverage Ledger, prompt, model.

## 3. Phân loại request
| Lời gọi | Endpoint | Trước | Sau |
|---|---|---|---|
| OCR, sinh truy vấn, sàng lọc | `generateContent` | bucket model (RPM+TPM) | bucket model (không đổi) |
| Đếm token (5 điểm gọi) | `countTokens` | bucket model, giữ chỗ TPM ước lượng | bucket `model:count_tokens`, 60 RPM, không TPM |
| Embedding | `embedContent` | bucket model embedding | bucket model embedding (không đổi) |
| Không gắn nhãn | — | bucket model | bucket model (bảo thủ; tên `operation` không bao giờ miễn quota) |

## 4. Cấu hình quota
| Model | Inference RPM | Inference TPM | `countTokens` RPM nội bộ | Nguồn |
|---|---:|---:|---:|---|
| gemini-3.1-flash-lite | 15 | 50.000 | 60 | mặc định runtime (quota công bố 250.000 TPM, **không tự tăng**) |
| gemini-3.5-flash-lite | 15 | 50.000 | 60 | như trên |
| gemini-embedding-2 | 100 | 30.000 | 60 | **phải đặt** `GEMINI_RUNTIME_MODEL_LIMITS_JSON={"gemini-embedding-2":{"rpm":100,"tpm":30000}}` |

Nếu không đặt JSON, embedding dùng mặc định 15 RPM / 50.000 TPM — TPM này **cao hơn** quota 30.000 đã xác nhận. Trong review mỗi truy vấn chỉ ~vài chục token nên không chạm, nhưng ingestion theo lô thì có thể. Launcher thử nghiệm (ngoài repo) đã đặt sẵn; môi trường deploy cần đặt tương tự.

## 5. An toàn RPM / TPM / RPD
- **RPM:** inference không đổi, vẫn ≤ 15/60 s mỗi model (test với 1 và 2 luồng, có retry).
- **TPM:** `generate_content` vẫn giữ chỗ `token đã đếm + max_output` trước khi gọi; một request vượt TPM bị từ chối, không gửi. Phần bỏ đi chỉ là giữ chỗ trùng của `countTokens`. Không có điều chỉnh sau phản hồi (như trước).
- **RPD: runtime không theo dõi.** Mỗi review ≈ 10 request inference trên 3.1, 8 trên 3.5, 6 embedding ⇒ trần lý thuyết ≈ 50 review/ngày (500 RPD). Cần giám sát thủ công.
- **Cấp project:** limiter là bộ nhớ của từng process. Quota Google tính theo project ⇒ **chỉ an toàn với đúng một worker**; nhiều worker/instance cần limiter dùng chung (seam `limiter_factory` đã có, chưa triển khai).
- **Deadline:** limiter chờ không tự kiểm tra deadline (hành vi cũ, không đổi); job vẫn bị giới hạn bởi timeout của worker.

## 6. Kết quả test
- Test mới: **15/15** (`test_cloud4h2_rate_limiter.py`): 8 đếm + 8 sinh; 16 sinh; hai model độc lập; embedding RPM/TPM; retry 429/504; bucket đếm có giới hạn; nhãn lạ/không nhãn; TPM input; 2 luồng; cha/con mismatch fail closed; replay workload.
- Toàn bộ backend: **3.686 đạt, 20 bỏ qua, 5 lỗi** ở lần chạy đầu:
  - 2 lỗi `test_query_generation_concurrency` — test cũ gộp đếm token vào cửa sổ inference; đã sửa cách đo (inference ≤ 4/60 s vẫn được kiểm), chạy lại đạt.
  - 3 lỗi `test_legal_reasoning_risk_heldout` — **baseline**: lỗi y hệt trên `HEAD` sạch (worktree tạm, 3 failed / 7 passed), không liên quan limiter.
- Sau sửa: 70/70 ở nhóm runtime + config/telemetry + concurrency + 4H.2. Chưa chạy lại toàn bộ 21 phút sau khi sửa test (chỉ tệp test đó thay đổi).
- `ruff`: sạch. `pip check`: sạch. `git diff --check`: sạch. Không có secret trong diff.

## 7. So sánh workload Cloud-4H.1 (đồng hồ ảo, provider trả ngay — **không phải latency Cloud**)
| | Trước | Sau |
|---|---:|---:|
| Tổng request | 46 | 46 |
| Slot inference 3.1-flash-lite | 18 | 10 |
| Slot inference 3.5-flash-lite | 16 | 8 |
| Slot bucket embedding | 12 | 6 |
| Request trong bucket `countTokens` | 0 | 22 |
| Chờ limiter (ảo) | 120 s | 0 s |

Dự kiến thực tế: hai lần chờ ≈ 50 s của lần live (tổng ≈ 100 s tường) biến mất, review ≈ 161 s → khoảng 60–70 s **nếu** Gemini phản hồi như lần trước. Con số này là suy luận, chưa đo.

## 8. Rủi ro còn lại
1. Giả định `countTokens` không tính vào quota inference chưa được kiểm chứng live; nếu sai sẽ thấy HTTP 429 (không retry ở sàng lọc ⇒ điều khoản incomplete).
2. Không theo dõi RPD; không có trần cứng tổng request/chi phí.
3. Limiter theo process: không an toàn với > 1 worker.
4. Hợp đồng > 15 điều khoản vẫn chờ limiter (đúng quota).
5. Các giới hạn cũ từ Cloud-4H.1 (incomplete do model, preamble, link nguồn) không đổi.

## 9. Kế hoạch xác minh live tối thiểu (cần chủ dự án phê duyệt riêng)
Một review, cùng PDF đã che, một worker, không retry, launcher đã có `GEMINI_RUNTIME_MODEL_LIMITS_JSON` và `GEMINI_RUNTIME_COUNT_TOKENS_RPM=60`. Đạt khi: 0 lỗi 429; telemetry `quota_bucket=count_tokens` có 22 dòng; `limiter_wait_ms` inference ≈ 0; vẫn 46 request; kết quả báo cáo cùng dạng lần trước.

## 10. Release
Mã sẵn sàng cho bước xác minh live ở mục 9. Chưa nên deploy trước lần chạy đó vì rủi ro 1 chỉ kiểm được trên Cloud.
