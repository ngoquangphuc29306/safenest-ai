# AI Engine clean PR readiness

## Kết quả

**Trạng thái: `PR_READY`**, với giới hạn MVP nêu bên dưới. Nhánh PR mới `feature/ai-engine-clean-pr` được tạo từ `origin/dev` tại `4019ddb58aec9ca966135182399e4276639d4e71`. Working tree gốc `feature/RAG-Legal-System` không bị sửa hoặc viết lại; không có push hay tạo PR.

## Lịch sử và phạm vi

- Audit thực tế tìm thấy **21 commits** trong `origin/dev..feature/RAG-Legal-System`, không phải 24 như số liệu đầu vào. Branch mới giữ nội dung code phụ thuộc cần thiết, không cherry-pick lịch sử thử nghiệm.
- Một commit code trên nhánh PR: `bcd3cad` — `feat(ai): assemble clean legal review MVP pipeline` (**134 files**, 30,504 insertions, 74 deletions). Các phần liên quan chặt chẽ được gộp để giữ parser, retrieval, DTO và integration có thể kiểm thử cùng nhau.
- Dependencies được giữ từ các thay đổi cũ: legal parser/chunker và activation (`ae295ef`, `2f2d943`, `47b56cd`, `8f8b8db`, `f883b39`); embedding, eligibility và ingestion (`9474405`, `4ba5fe4`, `4d93015`, `46f82f2`); retrieval/review (`03dc319`, `a6d45f1`); và các atomic changes OCR/runtime/planning/reasoning/tests (`69671e8`, `ef743c0`, `fd77053`, `f9a0b3a`, `2072730`, `41d1ccf`). Chỉ lấy file cần thiết; không mang nguyên commit history vào nhánh PR.
- Có **76 đường dẫn `.tmp` trong lịch sử nhánh nguồn**; không có `.tmp` trong tree hoặc diff của nhánh PR. Không có raw Gemini response, hợp đồng thuê riêng tư, private review output, `.env` thật, corpus snapshot hay embedding artifact trong nhánh.
- Giữ parser HTML test fixtures công khai/synthetic có trong thay đổi nguồn vì test parser và corpus pipeline dùng chúng. Nội dung fixture không được chỉnh sửa. Không đưa các private contract fixtures vào Git.
- `AI_PIPELINE.md`, `backend/data/legal-corpus*`, tài liệu nghiên cứu ngoài phạm vi và các private artifacts không có trong diff PR.

## Kiểm tra tree và bảo mật

- Merge base với `origin/dev`: `4019ddb58aec9ca966135182399e4276639d4e71`.
- Diff cuối: **135 files** (134 file code/scope MVP và báo cáo readiness này); không có untracked dependency cần cho runtime. `git diff --check` và `git diff --cached --check`: PASS.
- Quét staged diff không tìm thấy mẫu Google API key, Supabase secret hoặc private key. Quét tên file không tìm thấy `.tmp`, `.env` thật, raw response hay private contract artifact. Các báo cáo chỉ có nội dung handoff đã ẩn danh.
- Không thấy thay đổi AI Engine xung đột với `origin/dev`; nhánh mới bắt đầu chính xác tại merge commit hiện có của `origin/dev`. Không có remote refresh bổ sung trong lượt này.

## Kiểm thử trên worktree PR

Pytest chạy từ `E:\project\safenest-ai-pr-clean\backend`; `app.__file__` xác nhận import code từ worktree PR. Worktree không có `.venv`, nên dùng Python environment của backend hiện có chỉ làm nơi cung cấp dependencies; không import source code hoặc private artifacts từ worktree gốc.

- Targeted AI suite: **102 passed, 10 skipped**.
- Full backend suite: **693 passed, 19 skipped, 1 warning**. Các skip được ghi rõ cho legal corpus snapshots/audit artifacts không thuộc PR và private live artifacts không được đưa vào Git.
- Ruff: PASS.
- `pip check`: PASS.
- `git diff --check`: PASS.
- Warning duy nhất: Starlette cảnh báo việc dùng `httpx` qua `TestClient` sẽ deprecated.

## Giới hạn cần nêu trong PR

Giữ trạng thái `MVP_READY_WITH_LIMITATIONS`: Gemini Legal Reasoning có thể bị validator từ chối; deterministic contract-only fallback vẫn cần thiết. Source-Checked Context là tài liệu tham khảo, không phải `ValidatedEvidence`; hiệu lực/phạm vi áp dụng pháp luật chưa được xác minh và human review chưa phê duyệt tính đúng đắn pháp lý. Live E2E trước đó chứng minh luồng chạy trong giới hạn đã duyệt, không chứng minh độ chính xác pháp lý hoặc độ ổn định thống kê.

## Git cuối

Commit code: `bcd3cadad416f609154bdb6c237bd38a4ca99762`. Báo cáo này được thêm trong commit tài liệu riêng sau đó. Nhánh PR chỉ đi trước `origin/dev`; không push hoặc mở PR.
