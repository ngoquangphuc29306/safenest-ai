# AI Engine codebase audit và safe cleanup

## Kết quả

Nhánh hiện tại: `feature/RAG-Legal-System`. Working tree đã có nhiều file modified/untracked trước audit; không stage, commit, push, reset, checkout hoặc xóa chúng. **Không có file AI nào đạt mức `DELETE_SAFE` sau kiểm tra dependency, nên lượt này không xóa file.** Đây là cleanup an toàn ở mức phân loại và chốt ranh giới atomic commits; không đổi pipeline.

Các thay đổi tracked trong `backend/app` liên quan OCR/segmentation, Gemini runtime/query/embedding và retrieval; các module MVP reasoning/report cùng nhiều tests/scripts đang untracked. `docs/ai/AI_PIPELINE.md`, corpus legal, HTML fixtures, các thư mục `.tmp-*`, `.agents`, `.codegraph` và cấu hình repo khác không được quy thuộc chắc chắn cho cleanup AI Engine, nên giữ nguyên. Git status/diff không cung cấp tác giả của từng thay đổi local.

## Phân loại

| Nhóm file | Quyết định | Bằng chứng / lý do |
|---|---|---|
| `backend/app/integrations/ai/gemini_ocr.py`, `gemini_legal_queries.py`, `gemini_embedding.py`, `gemini_legal_reasoning.py`, `runtime.py` | `KEEP` | OCR, Generator v1, embedding, reasoning và giới hạn request thực tế của MVP. |
| `backend/app/services/extractions.py`, `contract_legal_retrieval.py`, `legal_retrieval.py`, `legal_query_planning.py`, `mvp_contract_review.py`, `legal_reasoning_mvp.py`; DTO tương ứng trong `app/schemas` | `KEEP` | Segmentation, Hybrid Retrieval, Self-Correction, Source-Checked Context, validators/fallback và Risk Report. |
| `backend/app/integrations/ai/gemini_semantic_query_planner.py`, `gemini_semantic_query_planner_lite.py`; `backend/app/services/semantic_legal_query_planning.py`, `semantic_legal_query_planning_lite.py` | `KEEP` | Chưa được dùng làm mặc định, nhưng reasoning/retrieval còn import `_classify`, `_normalized`, `_PRESUPPOSITION`, `_bind_quote`, `LITE_PLANNER_VERSION`; mode opt-in và regression tests còn dùng. Xóa sẽ làm hỏng đường MVP hiện tại. |
| Tests AI/OCR/retrieval hiện có, gồm `test_mvp_contract_review.py`, `test_legal_reasoning_mvp.py`, `test_gemini_legal_reasoning_mvp.py`, `test_semantic_*`, `test_gemini_legacy_schema_control.py` | `KEEP` | Bảo vệ grounding, fallback, budgets và đường prototype được import gián tiếp. Không xóa test chỉ vì module chưa là default. |
| `backend/scripts/run_ai_engine_live_mvp.py`, `run_multipage_ai_engine_e2e.py`, `run_saved_rag_reasoning_retest.py`, `reconcile_ai_engine_saved_reasoning.py` | `KEEP` | Runner/replay tái hiện E2E và smoke test, có dependency liên module; giữ cho bàn giao và kiểm chứng. Không chạy live trong audit này. |
| `backend/scripts/gemini_legacy_schema_control.py`, `gemini_semantic_lite_phase1c.py`, `gemini_semantic_lite_phase1e.py`, `evaluate_semantic_lite_offline.py` | `REVIEW_REQUIRED` | Scripts lịch sử, nhưng tests/runner khác hoặc tài liệu vẫn tham chiếu; cần quyết định lưu trữ/reproducibility riêng trước khi xóa. `gemini_legacy_schema_control.py` còn được live runner import. |
| Tài liệu Phase v2/Lite và các báo cáo live/human review trong `docs/ai/` | `REVIEW_REQUIRED` | Lưu bằng chứng lịch sử và link tới scripts; một số tài liệu chưa tracked. Không gộp/xóa trong cleanup này. |
| Private fixtures/artifacts trong `backend/tests/fixtures/contracts/review_output/` | `REVIEW_REQUIRED` | Có dữ liệu hợp đồng và raw Gemini output, đã Git-ignored; không đọc/xóa/đưa vào Git ngoài nhu cầu kiểm chứng riêng. |
| PaddleOCR/RapidOCR/VietOCR prototype | `DELETE_SAFE`: không có ứng viên | Tìm filename và nội dung trong `backend`/docs không thấy module hoặc dependency tương ứng để xóa. |

Dependency được kiểm tra bằng `rg` trên Python, scripts và docs, cùng `git ls-files` để phân biệt tracked/untracked. File raw smoke test `freeze20261101c/raw_gemini_proposal.json` được `git check-ignore` xác nhận nằm trong vùng ignored. Tìm static imports không đủ chứng minh file không dùng, nên không dùng kết quả đó làm lý do xóa.

## Kiểm thử

Chỉ thêm tài liệu audit; không sửa/xóa code. Chạy offline với `PYTHON_DOTENV_DISABLED=1`: targeted AI tests **52 PASS**; full backend suite **816 PASS, 1 warning** (Starlette TestClient deprecation); Ruff **PASS**; `pip check` **PASS**; `git diff --check` **PASS**. Không gọi Gemini, Embedding hoặc Supabase.

## Gợi ý chia atomic commits sau này

1. OCR và multi-page segmentation: extraction DTO/service, provenance tests.
2. Query Generator v1, runtime telemetry và Gemini configuration/tests.
3. Retrieval, Self-Correction, Source-Checked Context và tests.
4. Gemini Legal Reasoning, deterministic validators, Risk Report và tests.
5. Diagnostic scripts và tài liệu liên quan, sau khi người phụ trách quyết định giữ hoặc lưu trữ prototype.

Không đưa private artifacts, `.env`, corpus, `.tmp-*` hay thay đổi ngoài phạm vi AI vào các commits này. Đây là danh sách chuẩn bị, chưa stage hoặc commit.

## Giới hạn MVP cần bàn giao

Trạng thái `MVP_READY_WITH_LIMITATIONS`: live Gemini reasoning đã trả JSON nhưng proposal gần nhất bị guard `reasoning_contract_actor_narrowed` từ chối; fallback contract-only vẫn cần. Legal observations từ source-checked contexts là thông tin tham khảo, chưa được human review và chưa xác minh hiệu lực/phạm vi áp dụng. Một smoke test không chứng minh độ ổn định hoặc tính đúng đắn pháp lý.
