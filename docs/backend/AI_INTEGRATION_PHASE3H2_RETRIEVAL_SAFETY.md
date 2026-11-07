# AI × Backend — Phase III-H2: an toàn khi cạn budget/retrieval và đánh giá regeneration

Ngày 2026-11-04. Nhánh `feat/ai-legal-rag-integration`, HEAD `9908543` (mọi thay đổi III-A…H2 chưa commit).
Không gọi Gemini/Supabase, không chạy SQL/migration, không đổi deadline/lease/pacing/budget production, không sửa AI core, không đổi public schema, không bật API/worker, không đọc/sửa `.mcp.json`.
Trạng thái: **đã sửa lỗi an toàn P0 ở mức bridge (offline). Cache retrieval: CHƯA triển khai (deferred, có blocker).**

## 1. Root cause (Task 1)

### 1.1 Luồng xử lý lỗi retrieval
| Bước | Thành phần | Hành vi (từ code) |
|---|---|---|
| 1 | Parent `RetrievalBroker.handle` (`legal_rag_boundary.py`) | Vượt budget ⇒ `RetrievalRefused("RETRIEVAL_BUDGET_EXCEEDED")` (dòng 220). Đóng broker ⇒ `RETRIEVAL_UNAVAILABLE`. Hết hạn ⇒ `RETRIEVAL_DEADLINE`. Fence từ chối ⇒ `RETRIEVAL_FENCED`. |
| 2 | Parent `bounded_ai._RetrievalSession.serve` | Trả `{"error": CODE}` về child (mã an toàn đã kiểm bằng regex). Timeout cửa sổ ⇒ `RETRIEVAL_DEADLINE`. Broker treo quá 4 lần ⇒ `RETRIEVAL_UNAVAILABLE`. Từ chối provenance ⇒ **`ProvenanceError` làm hỏng cả review** (không đi qua AI core). |
| 3 | Child `BrokeredLegalRetrievalRepository` | Biến lỗi thành `LegalVectorStoreError(code)`. |
| 4 | AI core `MvpContractReviewService._retrieve_query` (`mvp_contract_review.py` ~1028) | Bắt `_SERVICE_ERRORS` ⇒ `failure="service"` (hoặc `"data"` cho lỗi dữ liệu). **Mã cụ thể (ví dụ BUDGET_EXCEEDED) bị bỏ** ở đây. |
| 5 | AI core `_prepare_clause` | Ghi attempt `outcome="abstain"`, `relevance_grade="insufficient"`, mọi số đếm = 0. Thêm cờ `RETRIEVAL_SERVICE_UNAVAILABLE` / `RETRIEVAL_DATA_INVALID`. Sau 2 lỗi liên tiếp trong một contract: `RETRIEVAL_CIRCUIT_OPEN`, các truy vấn sau thành `budget_blocked`. |
| 6 | AI core `_finalize_clause` → item | Cờ nằm trong `item.review_flags`. **Không** thêm lý do nào vào `screening_incomplete_reasons` (danh sách chỉ có `no_reasoner`, `source_blocked`, `budget_exhausted`, `provider_error`, `unit_too_long`, `items_rejected`, `no_selectable_text`, `not_recorded`). |
| 7 | Report Bridge (`report_bridge.py`) | Cờ chỉ được render thành dòng văn bản "Cờ kiểm tra của AI: …". Quy tắc hạ cấp chỉ xét `essential_content_lost` và `screening_status == incomplete`. |
| 8 | `generate_validated_report` | `completed` nếu không hạ cấp. |

### 1.2 Trả lời các câu hỏi của Task 1
1. **`RETRIEVAL_BUDGET_EXCEEDED` được xử lý ở đâu?** Sinh tại parent broker; đi tới AI core dưới dạng `LegalVectorStoreError`; AI core xử lý như mọi lỗi dịch vụ khác.
2. **AI core ghi nhận gì?** Attempt `abstain` (không phân biệt với "không tìm thấy"), cờ `RETRIEVAL_SERVICE_UNAVAILABLE`, và sau 2 lỗi liên tiếp `RETRIEVAL_CIRCUIT_OPEN`. Không có thay đổi nào ở `screening_status`.
3. **Vì sao báo cáo vẫn `completed`?** Bridge đưa cờ vào văn bản nhưng không coi đó là mất độ phủ. Bằng chứng: spawn test ban đầu cho `'completed' == 'needs_attention'` (xem §4). Nguyên nhân phụ (đã sửa, §3): `RETRIEVAL_DATA_INVALID` chứa từ `INVALID` mà policy đọc là phán quyết pháp lý, khiến candidate hỏng.
4. **Các trường hợp tương tự:**

| Trường hợp | Đường đi | Trước H2 | Sau H2 | Kiểm chứng |
|---|---|---|---|---|
| Budget cạn | service ⇒ cờ | `completed` | `needs_attention` | spawn test + mutation |
| Timeout cửa sổ đọc | `RETRIEVAL_DEADLINE` ⇒ service | `completed` | `needs_attention` | `test_a_hung_legal_retrieval…` (siết assertion) |
| Broker đóng/treo | `RETRIEVAL_UNAVAILABLE` ⇒ service | `completed` (suy luận từ code) | `needs_attention` | suy luận từ code, chưa có test riêng |
| Lỗi dữ liệu | `RETRIEVAL_DATA_INVALID` ⇒ data | **`failed` do policy** | `needs_attention` | bridge test parametrized |
| Circuit mở | `RETRIEVAL_CIRCUIT_OPEN` | `completed` | `needs_attention` | bridge test parametrized |
| Lease mất | receipt bị từ chối ⇒ không đọc DB | `failed`, không report | không đổi | E2E có sẵn (pass) |
| Từ chối provenance | `ProvenanceError` | review `failed` | không đổi | suy luận từ code |
| Rỗng hợp lệ | attempt `abstain`, không cờ lỗi | `completed` | `completed` | guard test (pass) |
| Vượt giới hạn số truy vấn | `MVP_RETRIEVAL_QUERY_CAP_PARTIAL` | `completed` | `completed` | guard test (pass) |

5. **Phân biệt "không tìm thấy" với "không thể truy xuất"?** Ở mức AI core, cả hai đều là `abstain`/`insufficient`. Khác biệt duy nhất là cờ lỗi. **Chưa phân biệt được "hết budget" với "dịch vụ lỗi"**: cả hai cùng là loại `service`, mã cụ thể bị AI core bỏ. Muốn tách cần đổi AI core (không làm trong phase này) — xem §9.
6. **Tín hiệu có sẵn trong schema:** `query_attempts[].outcome/relevance_grade/*_count`, `retrieval_status` (4 giá trị), `review_flags`, `screening_status` + `screening_incomplete_reasons`, `screening_coverage`. **Không có lý do "retrieval incomplete" trong `ScreeningIncompleteReason`** (Literal công khai). Thêm một giá trị là thay đổi public schema ⇒ không làm, đề xuất ở §9.

## 2. Thiết kế sửa (P0, không đổi schema, không đổi AI core)
Nguyên tắc: **thất bại retrieval không phải là sàng lọc hợp đồng chưa xong.** Sàng lọc rủi ro trên văn bản điều khoản vẫn hoàn tất; cái thiếu là căn cứ pháp luật tham khảo. Báo cáo không được đọc như "đã kiểm tra đầy đủ", nên dùng tín hiệu conservative đã có: `DEGRADED` ⇒ `needs_attention`. `screening_status` của từng item **không đổi**.

Các thay đổi (đều trong `app/services/report_bridge.py`):
- `RETRIEVAL_FAILURE_FLAGS = {RETRIEVAL_SERVICE_UNAVAILABLE, RETRIEVAL_DATA_INVALID, RETRIEVAL_CIRCUIT_OPEN}`. Empty retrieval và cap KHÔNG nằm trong tập này.
- Đếm `retrieval_failed` = số item có cờ trong tập trên. Nếu > 0: thêm dòng giới hạn `TEXT_RETRIEVAL_INCOMPLETE` (có số lượng) và hạ `DEGRADED` (chỉ khi đang `ACCEPTABLE`, không bao giờ nâng cấp).
- `RETRIEVAL_FAILURE_LABELS`: render ba mã trên thành nhãn tiếng Việt thay vì mã thô. Lý do: `RETRIEVAL_DATA_INVALID` chứa `INVALID` (từ "không hợp lệ" của policy); policy coi là phán quyết ⇒ `SCHEMA_VALIDATION_FAILED` ⇒ regeneration rồi `failed`. Các mã khác giữ nguyên hành vi cũ.

## 3. Các thay đổi file (Phase H2)
| File | Loại | Nội dung |
|---|---|---|
| `backend/app/services/report_bridge.py` | sửa | tập cờ lỗi retrieval, nhãn, dòng giới hạn, quy tắc hạ cấp |
| `backend/app/tests/test_report_bridge.py` | sửa | +3 nhóm test (failed ×3 tham số, empty, cap) và helper `with_retrieval`/`attempt_of` (lineage lấy từ `_lineage` của AI core) |
| `backend/app/tests/test_real_legal_rag_e2e.py` | sửa | `test_a_hung_legal_retrieval…` siết từ `{completed, needs_attention}` thành `needs_attention`. Assertion cũ chấp nhận cả hai nên không chứng minh được gì |
| `backend/app/tests/test_real_legal_rag_performance.py` | sửa (harness) | thêm tham số `wordings` (truy vấn tuỳ chọn) và `policy_factory`/`invalidate_first` đã có; không đổi số liệu H1 |
| `backend/app/tests/test_real_legal_rag_retrieval_safety.py` | **mới** | 4 test spawn thật (§4.3) |
| `docs/backend/AI_INTEGRATION_PHASE3H2_RETRIEVAL_SAFETY.md` | **mới** | báo cáo này |
Không đổi: AI core (`mvp_contract_review.py`, `legal_retrieval.py`, `contract_legal_retrieval.py`, `review_policy.py`, `review_quotes.py`), migrations, public schema, `AI_PIPELINE.md`, `bounded_ai.py`, `contracts.py`, cấu hình production.

## 4. RED / GREEN (bằng chứng đã chạy)

### 4.1 Bridge (`test_report_bridge.py`)
- RED: `test_a_clause_whose_legal_retrieval_failed_is_degraded_never_completed[SERVICE_UNAVAILABLE | CIRCUIT_OPEN]` và `[DATA_INVALID]` ⇒ `assert False` trên `quality_downgraded`.
- GREEN sau khi thêm tập cờ + quy tắc hạ cấp: hai trường hợp đầu pass.
- `[DATA_INVALID]` còn fail với `SCHEMA_VALIDATION_FAILED` ⇒ phát hiện lỗi policy false-positive (§2). GREEN sau khi thêm nhãn.
- Guard (pass trước và sau): `empty_legal_retrieval_is_not_an_error_and_stays_completed`, `query_cap_is_a_design_limit…`.
- Kết quả: `test_report_bridge.py` **91 passed**.

### 4.2 Spawn E2E
- RED ban đầu (trước fix): `test_a_hung_legal_retrieval…` ⇒ `'completed' == 'needs_attention'`.
- RED thứ hai (test budget ban đầu): **test của tôi sai**, không phải code. Một lượt đầy đủ chỉ cần 30 lần đọc mỗi loại (dưới 45) nên không cạn budget. Sửa: làm hỏng candidate lần 1 để ép lần regeneration là lượt duy nhất cạn ngân sách.
- RED thứ ba (sau sửa test budget, trước fix): `'completed' == 'needs_attention'`.
- **Mutation check:** tạm tắt nhánh hạ cấp retrieval (`or retrieval_failed > 0` ⇒ `or False`) ⇒ `test_an_exhausted_retrieval_budget…` và `test_a_hung_legal_retrieval…` **đều fail**; khôi phục từ bản sao, `cmp` xác nhận khớp.
- GREEN: cả hai pass với fix.

### 4.3 Spawn E2E mới (`test_real_legal_rag_retrieval_safety.py`), 4 test
| Test | Kết quả | Ghi chú |
|---|---|---|
| budget cạn ở regeneration ⇒ không completed, giữ findings, ghi số điều khoản bị ảnh hưởng | pass (GREEN sau fix) | RED đã chứng minh qua mutation |
| regeneration vừa đủ ngân sách (180/180) ⇒ completed | pass | guard |
| tìm kiếm rỗng kích hoạt rewrite ⇒ 2 lần đọc/loại/truy vấn, vẫn completed | pass | guard; xác nhận rewrite tái hiện được |
| log phía parent không chứa điều khoản hay sentinel khi retrieval bị từ chối | pass | chỉ kiểm log của parent (child là tiến trình khác) |

### 4.4 Tái hiện rewrite (Task 3)
Trong AI core (không spawn): truy vấn rỗng ⇒ `retry` rồi `abstain` với truy vấn viết lại; 6 lần đọc/truy vấn. Truy vấn không chứa neo nguồn ⇒ `source_blocked`, không đọc DB. Rewrite **chỉ xảy ra với truy vấn đi qua cổng nguồn nhưng thiếu cụm neo** (ví dụ "hoàn lại tiền cọc khi hủy").

## 5. Bất biến an toàn (Task 2)
| Bất biến | Trạng thái | Bằng chứng |
|---|---|---|
| Budget cạn không cho `completed` | **Đạt** (có điều kiện: chỉ khi AI core đặt cờ) | spawn test + mutation |
| Lỗi provider, rỗng, thiếu budget không gộp thành một trạng thái | **Một phần**: rỗng tách riêng (guard); lỗi dịch vụ và budget đều là "service" ở AI core | §1.2 (5) |
| Giữ findings hợp lệ đã phân tích | **Đạt** | spawn test (`repository.report is not None`) |
| Không tạo citation giả | **Đạt** | `assert_no_legal_citation` (pass) |
| Không biến thiếu evidence thành "không có rủi ro" | **Đạt** | báo cáo luôn `overall = undetermined` và kèm dòng giới hạn |
| Không che lỗi bằng regeneration vô hạn | **Đạt** | tối đa 2 pass (code có sẵn, không đổi) |
| Provenance / lease / deadline giữ nguyên | **Đạt** | không đổi mã; E2E lease loss pass |
| Partial retrieval được ghi nhận | **Đạt** | spawn test đọc số điều khoản bị ảnh hưởng từ báo cáo cuối |

## 6. Regeneration và kế toán budget (Task 3)
| Kịch bản | Kết quả đo (2 child thật) | Ghi chú |
|---|---|---|
| Bình thường (3 điều khoản) | pass 1: 9 lần đọc; completed | H1 |
| Budget vừa đủ (15 điều khoản × 2 truy vấn, lần 2 làm hỏng) | 180/180 lần đọc, completed | `test_a_full_budget_regeneration…` |
| Budget không đủ ở regeneration (45/loại) | pass 1: 90; pass 2 bị từ chối một phần ⇒ **needs_attention**, báo cáo ghi số điều khoản bị ảnh hưởng | §4.3 |
| Query rewrite | 6 lần đọc/điều khoản ⇒ completed | §4.3 |
| Retrieval timeout | ⇒ needs_attention | E2E |
| Lease loss | không đọc DB sau khi receipt bị từ chối; không có report | E2E có sẵn |
Kế toán: một broker cho cả session (một budget). Regeneration **không reset** budget (đã kiểm: tổng đọc = tổng hai pass, không vượt limit). Mọi regeneration đều chạy lại toàn bộ retrieval và embedding (không cache).

## 7. Quyết định cache retrieval (Task 3): **DEFERRED — không triển khai**
Lý do (chưa chứng minh được các bất biến yêu cầu):
1. **Không giải quyết chi phí Gemini.** Embedding truy vấn chạy trong child trước khi gọi retrieval. Cache ở parent chỉ tiết kiệm lần đọc DB, không tiết kiệm request embedding/sinh truy vấn.
2. **Ngữ nghĩa budget chưa rõ.** Nếu cache hit *không* tính budget, regeneration có thể đọc nhiều hơn budget đã duyệt (vi phạm "không reset/không vượt"). Nếu cache hit *có* tính budget, cache không giải quyết vấn đề cạn budget. Đây là quyết định của owner.
3. **Khóa và vòng đời** (nếu sau này làm): phải ở parent, khóa `(namespace, hash(vector), lexical, limit, op)`, không dùng lại giữa job/tenant, không lưu kết quả lỗi/timeout/từ chối, huỷ khi review kết thúc, và vẫn đi qua kiểm tra lease cho mỗi lần đọc. Khả thi nhưng chưa được kiểm chứng.
Kết luận: **blocker** — cần owner quyết định (điểm 2) trước khi thiết kế tiếp.

## 8. Rủi ro còn lại
1. **Không tách được "hết budget" với "dịch vụ lỗi"** trong báo cáo: AI core bỏ mã cụ thể. Cả hai hiện cùng dòng giới hạn. Muốn tách cần đổi AI core.
2. **`screening_status` vẫn `complete` cho điều khoản có retrieval lỗi.** Mất độ phủ chỉ hiện ở cấp báo cáo (DEGRADED + dòng giới hạn), không ở cấp từng điều khoản. Đưa xuống từng điều khoản cần thêm lý do công khai (schema).
3. **Cờ mã thô vẫn được render cho mọi mã khác** (`_flags`). Chỉ ba mã retrieval được gắn nhãn. Mã khác chứa từ như `INVALID`/`VOID` có thể gây cùng lỗi policy nếu AI core đặt chúng vào `review_flags`. Hiện chưa thấy trường hợp thực tế trong các cờ MVP.
4. **Regeneration chạy lại toàn bộ**, tốn Gemini gấp đôi (trừ OCR). Không đổi trong phase này.
5. **Mọi kết quả là từ fake.** Chưa có Gemini/Supabase thật; tần suất 429/timeout thật chưa biết.
6. **Hai nhánh chưa có test spawn riêng:** từ chối provenance (`ProvenanceError`) và broker đóng/treo. Đã suy luận từ code.

## 9. Quyết định cần owner duyệt
1. **Tách trạng thái theo điều khoản:** thêm lý do công khai (ví dụ `retrieval_incomplete`) vào `ScreeningIncompleteReason` và coi là `incomplete`? Đây là thay đổi public schema. Hiện làm ở mức báo cáo (DEGRADED).
2. **Cache hit có tính vào budget không?** Quyết định này quyết định có cache được hay không (§7).
3. **Tách "hết budget" và "lỗi dịch vụ"** trong AI core (truyền mã gốc): cần sửa AI core. Đồng ý cho một phase riêng?
4. **Ngân sách regeneration:** chấp nhận regeneration chạy lại toàn bộ với budget chung (hiện tại), hay thiết kế lại?

## 10. Kiểm thử và hồi quy
### 10.1 Lệnh đã chạy
- Targeted: `test_report_bridge.py` ⇒ **91 passed**; `test_real_legal_rag_retrieval_safety.py` ⇒ **4 passed**; `test_real_legal_rag_e2e.py` (gồm hung) và `test_real_legal_rag_performance.py` (10) ⇒ xem §10.2.
- `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py` ⇒ **All checks passed!**
- `compileall -q app scripts` ⇒ rc 0. `pip check` ⇒ **No broken requirements found.**

### 10.2 Full suite (môi trường ACL đúng)
Môi trường ACL đúng (`run_suite.py current hardened`), mã cuối của H2:
- **3 failed, 3116 passed, 20 skipped** (1089 s). So với baseline 3105 passed / 3 failed / 20 skipped: **+11 passed**, failed và skipped không đổi.
- 3 lỗi = đúng 3 case legacy `test_legal_reasoning_risk_heldout::test_heldout_unfaithful_proposals_are_rejected` (không sửa). Regression mới: 0. Lỗi môi trường: 0.
- Số +11 gồm các test thêm sau lần chạy baseline (3105): 5 test bridge mới (3 tham số + empty + cap), 4 test spawn mới, và 2 test H1 thêm sau đó (pacing, ngân sách khan hiếm). Tôi không đối chiếu từng test với baseline nên đây là cách giải thích, không phải kiểm kê.
- Test hiệu năng H1 (10 test) chạy riêng ở phase trước; không cộng vào baseline.

## 11. Trạng thái
- P0 an toàn: **đã sửa** ở mức bridge, có RED/GREEN và mutation check.
- Cache retrieval: **deferred / blocked** (§7).
- Không commit, không push, không đổi nhánh. Dừng tại checkpoint.
