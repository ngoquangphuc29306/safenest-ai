# SAFENEST AI — HYBRID LITE MVP: PHASED IMPLEMENTATION PLAN

**Mục tiêu nộp MVP:** 19/11/2026.

**Workspace:** `E:\project\safenest-ai-limitations`

**Branch:** `feature/ai-reasoning-improvements`

**Quy tắc bắt buộc:** Codex chỉ thực hiện **MỘT PHASE MỖI LẦN**, báo cáo, dừng để người phụ trách review và phê duyệt phase tiếp theo.

## 1. Product scope: Contract Risk First — Legal Evidence Optional

Báo cáo cho mỗi điều khoản đáng chú ý:
1. **Trích dẫn nguyên văn** từ hợp đồng, kèm trang, source span và provenance.
2. **Rủi ro tiềm ẩn / điều chưa rõ**, không biến giả định thành sự kiện.
3. **Lý do cần chú ý**, bảo toàn chủ thể, nghĩa vụ/quyền, điều kiện, ngoại lệ, thời hạn.
4. **Câu hỏi cụ thể** sinh viên nên trao đổi với chủ nhà.
5. **Nguồn pháp luật tham khảo (tùy chọn)**: chỉ khi quote/index/provenance hợp lệ; ghi rõ hiệu lực và phạm vi áp dụng chưa xác minh. Nếu thiếu nguồn, report contract-only vẫn phải hữu ích.

Không đưa ra kết luận hợp pháp/trái pháp luật chưa được xác minh. Không bắt buộc mọi risk phải có legal note.

**Giữ:** Gemini OCR, multi-page segmentation, Query Generator v1, Gemini Embedding 2, Supabase Hybrid Retrieval, bounded Self-Correction, Source-Checked Context, Gemini Legal Reasoning, validation provenance, deterministic fallback.

**Hoãn:** GraphRAG/Neo4j, Cross-Encoder re-ranking production, LLM multi-hop agent, fine-tuning, IRAC nhiều tầng, partial acceptance nếu phải thay đổi schema lớn.

## 2. Nguyên tắc tổng quát hóa — áp dụng cho MỌI phase

- **Tuyệt đối không viết rule phụ thuộc Điều 4/Điều 6 hoặc hợp đồng mẫu:** không hard-code “30 ngày”, “hao mòn”, “khoản 2”, “bên nào/bên còn lại”, tên chủ thể, một Gemini raw response.
- Điều 4/Điều 6 và các artifact cũ chỉ là **regression fixtures**, không phải định nghĩa cho mọi hợp đồng.
- Xét quan hệ **actor → action → right/obligation → condition/exception → consequence**, kể cả Bên A/Bên B được định nghĩa khác nhau theo từng hợp đồng; quyền đối xứng và bất đối xứng; nguồn ở nhiều câu/trang.
- Regex có thể dùng cho cú pháp, nhận diện định dạng và exact match, nhưng **không được một mình quyết định đúng/sai ngữ nghĩa phức tạp**. Không tích lũy regex chỉ để pass từng fixture.
- **Hard validation (fail-closed):** schema, exact quote, source span/offset/hash, source identity, reference binding, provenance, `ValidatedEvidence` eligibility.
- **Semantic assessment:** `supported`, `contradicted`, `uncertain`. Chỉ bác bỏ ngữ nghĩa khi có căn cứ mâu thuẫn đủ rõ; `uncertain` không được hiển thị như kết luận, có thể chuyển thành câu hỏi hoặc fallback. Không chỉ hạ lỗi thành warning rồi hiển thị nguyên văn claim đáng ngờ.
- Dùng **development set** và **held-out evaluation set** tách biệt; không tối ưu guard dựa trên held-out rồi tiếp tục gọi nó là held-out.
- Có positive/negative/uncertain cases; gồm diễn giải đúng nhưng khác chữ và quote đúng nhưng diễn giải sai. Đo false acceptance/rejection, không suy ra accuracy hợp đồng thật từ synthetic.
- Tôn trọng code hiện tại, `AGENTS.md`, thay đổi local chưa commit. Không reset, stash, rewrite history, commit, push hoặc tạo PR khi chưa được yêu cầu.
- Không sửa `docs/ai/AI_PIPELINE.md`, legal corpus, Supabase namespace, DB migrations, `ValidatedEvidence`; không thay đổi phần frontend/API/worker/auth của đồng đội.
- Không gọi API Gemini, Embedding, Supabase hoặc phát sinh chi phí khi chưa được duyệt riêng; không commit private artifacts, `.env`, raw provider outputs.
- Cuối mỗi phase: chạy checks, ghi PASS/FAIL/SKIP, phạm vi file đã đổi, blockers; **DỪNG để review**, không tự tiếp tục phase kế tiếp.

---

## PHASE 0 — Baseline & Environment Stabilization (P0)

**Mục tiêu:** Xác nhận baseline tests trước khi tiếp tục sửa AI.

**Việc phải làm:**
1. Xác nhận Git status/branch và các generalization fixes chưa commit. Không ghi đè.
2. Điều tra traceback **6 embedding smoke-test failures** nghi do thiếu dữ liệu múi giờ `Asia/Ho_Chi_Minh` / `tzdata`. Chỉ điều chỉnh môi trường/dependency khi có bằng chứng; không sửa production business logic để che lỗi.
3. Chạy targeted tests, full backend tests, Ruff, `pip check`, `git diff --check`; không tự `skip`/`xfail` lỗi.
4. Phân biệt test bị skip có chủ đích do thiếu private fixtures với lỗi thật.

**Deliverable:** `docs/ai/PHASE_0_BASELINE.md` (lệnh, môi trường, PASS/FAIL/SKIP, nguyên nhân).

**Gate:** Không còn test failure chưa giải thích trong môi trường đã cấu hình. Nếu chưa xử lý được, dừng và báo blocker. **Không refactor validation trong Phase 0.**

---

## PHASE 1 — Contract Risk Report Reliability (P0, quan trọng nhất)

**Mục tiêu:** Contract-only report đáng tin và hữu ích trên nhiều cấu trúc hợp đồng, không phụ thuộc Legal RAG.

**Việc phải làm:**
1. Audit `gemini_legal_reasoning.py`, `legal_reasoning_mvp.py`, `mvp_contract_review.py` và DTO hiện tại.
2. Kiểm tra xem mỗi claim có giữ đúng chủ thể, hành động, quyền/nghĩa vụ, điều kiện, thời hạn, ngoại lệ, mức độ chắc chắn hay không.
3. Phân loại rule: hard invariant; semantic contradiction có chứng cứ; heuristic chưa chắc chắn. Chỉ sửa/giảm false rejection khi có positive/negative tests chứng minh, không xóa hàng loạt guard.
4. Đảm bảo report trình bày: exact quote + potential risk + reason + questions; `deterministic_fallback` vẫn tạo contract-only result có grounding.
5. Giữ atomic rejection nếu schema có shared `explanation`/`questions` khiến chưa thể chứng minh tính độc lập từng item; không làm refactor lớn.
6. Chạy test trên **nhiều chủ đề và cách diễn đạt**: đặt cọc, điện/nước, sửa chữa, tăng giá, chấm dứt, bồi thường, quyền riêng tư; Bên A/Bên B; hai quyền trái chiều; phủ định/ngoại lệ; 7/15/30/60 ngày và không có hạn; điều kiện qua nhiều câu/trang; cùng số khác đơn vị.
7. Bổ sung positive, negative, uncertain và held-out cases. Không sửa rules nhằm pass held-out trong cùng lượt đánh giá.

**Deliverable:** `docs/ai/PHASE_1_CONTRACT_RISK_REPORT.md` + tests + ví dụ report synthetic không chứa PII.

**Gate:** Bảo toàn hard grounding; không có false acceptance nghiêm trọng đã biết trong tập kiểm thử; ghi rõ false rejection và limitations; fallback hoạt động; full offline quality gates PASS. **Không tuyên bố correctness với hợp đồng thật.**

---

## PHASE 2 — Legal Evidence Optional & Source Sufficiency (P1)

**Mục tiêu:** Khi có căn cứ, bổ sung legal references; khi không, contract-only report vẫn hoạt động.

**Việc phải làm:**
1. Audit retrieval hiện tại (Query Generator v1 → Hybrid Retrieval → Self-Correction bounded → Source-Checked Context).
2. Kiểm tra metadata hiện có; nếu có quan hệ cấu trúc rõ và an toàn, bổ sung **deterministic parent/exception lookup** đúng document/scope/version/source identity. Không tự suy diễn quan hệ.
3. Nếu dẫn chiếu ngoại lệ nhưng không lấy được nội dung, hiển thị trạng thái thiếu nguồn; không bịa nội dung hoặc kết luận hiệu lực luật.
4. Legal notes có exact quote, reference index, provenance; giữ distinction `Source-Checked Context` vs `ValidatedEvidence`.
5. Đảm bảo RAG timeout, thiếu nguồn hoặc legal note bị từ chối **không làm mất report contract-only**, và không rò claim sai qua shared explanation.
6. Không thêm reranker, graph DB, multi-hop agent hoặc cơ chế kiểm định hiệu lực toàn diện.

**Tests:** no reference, wrong reference, referenced clause absent, duplicate clause IDs in different documents, correct parent-child relation, scope mismatch, retrieval failure/fallback.

**Deliverable:** `docs/ai/PHASE_2_OPTIONAL_LEGAL_EVIDENCE.md` + tests.

**Gate:** Contract-only path bền vững; legal notes không có citation bịa hoặc thiếu grounding; full offline checks PASS; limitations minh bạch.

---

## PHASE 3 — Independent Evaluation & Bounded Live Plan (P1)

**Mục tiêu:** Đo chất lượng thay vì chỉ chạy thêm các unit tests viết cùng guard.

**Việc phải làm:**
1. Chốt **5–10 hợp đồng đa dạng** được phép sử dụng trong kho private, nếu có. Nếu chỉ có synthetic, báo rõ giới hạn.
2. Rubric do người review gán nhãn: actor-right mapping, conditions, quote/provenance, unsupported inference, câu hỏi hữu ích, retrieval relevance, legal note applicability/unknowns.
3. Chạy offline evaluation trên dữ liệu chưa dùng để tuning; thống kê accepted-correct, rejected-incorrect, accepted-incorrect, rejected-correct; sample size và loại lỗi.
4. Đề xuất live evaluation có **cụ thể** clause count, API caps, chi phí dự trù, timeout, stop condition, private artifact storage. **Không thực hiện bất kỳ live call nào trong phase này nếu chưa có phê duyệt riêng.**
5. Human review phải ghi rõ là pending nếu chưa được người chuyên môn đánh giá; không tự tuyên bố legal validity.

**Deliverable:** `docs/ai/PHASE_3_HYBRID_LITE_EVALUATION.md` + rubric và bảng case ẩn danh.

**Gate:** Có bằng chứng và các hạn chế rõ ràng; biết lỗi nào cần ưu tiên cho demo; không suy ra stability từ một lần live thành công.

---

## PHASE 4 — Demo Integration & MVP Freeze (P0)

**Mục tiêu:** Bàn giao MVP demo thực sự dùng được, không bổ sung công nghệ AI mới.

**Việc phải làm:**
1. Kiểm tra DTO và interface với backend/frontend; không tự thay đổi code do teammate sở hữu.
2. Đảm bảo contract report hiển thị quote, vị trí trang, risk, reason, questions, optional legal evidence, OCR uncertainty và fallback status.
3. End-to-end checks: happy path, OCR uncertainty, no retrieval, invalid Gemini output, deterministic fallback, legal note unverified.
4. Sửa **chỉ những blocker demo**; full regression tests; ghi rõ known limitations và kịch bản demo.
5. Commit/push/PR chỉ khi chủ dự án yêu cầu riêng.

**Deliverable:** `docs/ai/PHASE_4_DEMO_FREEZE.md`, demo checklist, handoff.

**Gate:** Người dùng tải hợp đồng và nhận được report contract-first hữu ích; fallback an toàn; nguồn gắn đúng; không hứa hẹn tư vấn pháp lý đã xác minh.

---

## Lịch đề xuất (có thể điều chỉnh)

| Thời gian | Phase |
|---|---|
| 01–03/11 | Phase 0 |
| 04–08/11 | Phase 1 |
| 09–11/11 | Phase 2 |
| 12–14/11 | Phase 3 |
| 15–18/11 | Phase 4 |
| 19/11 | Nộp MVP |

**Nếu thiếu thời gian:** Bắt buộc ưu tiên **Phase 1 + Phase 4**. Phase 2 chỉ làm đến mức legal reference không gây lỗi hoặc gây hiểu nhầm; Phase 3 tối giản nhưng không bỏ đánh giá hành vi. Không mở dự án GraphRAG/re-ranking trước deadline.

---

## Prompt mẫu gửi Codex cho từng phase

> Hãy đọc `docs/ai/SAFENEST_HYBRID_LITE_PHASED_IMPLEMENTATION_PLAN.md`, `AGENTS.md` và code hiện tại. **Chỉ thực hiện PHASE [N]**, không bắt đầu phase tiếp theo. Giữ tất cả uncommitted changes hợp lệ, không reset/commit/push/gọi API thật. Tuân thủ mọi nguyên tắc tổng quát hóa: không hard-code theo Điều 4/Điều 6, cụm từ, số ngày hay Gemini output cũ; regex không được tự chứng minh semantic correctness. Bổ sung positive/negative/uncertain tests và held-out cases. Chạy các quality gates của phase và viết báo cáo deliverable, liệt kê file thay đổi, PASS/FAIL/SKIP, remaining limitations. **Hoàn thành PHASE [N] rồi DỪNG để tôi review/phê duyệt trước PHASE [N+1].**

### Checklist review trước khi chuyển phase
- [ ] Không làm vượt phạm vi phase hoặc sửa file bị cấm.
- [ ] Không thêm rule phụ thuộc một hợp đồng cụ thể.
- [ ] Có positive/negative/uncertain tests và held-out evaluation hợp lý.
- [ ] Source quote, provenance, reference binding và legal-status policy không suy giảm.
- [ ] Kết quả PASS/FAIL/SKIP và limitations được ghi trung thực.
- [ ] Chủ dự án đã review và cho phép mở phase tiếp theo.
