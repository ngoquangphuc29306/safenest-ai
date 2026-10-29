# Draft PR chuẩn bị — chưa tạo trên GitHub

Title đề xuất: `feat(backend): add MVP listing, verification and contract lifecycle`

Source `feat/backend-mvp-completion-dev` → target `dev`, nền `4019ddb`. PR #1 đã merge,
không cập nhật PR Week 1 hoặc mở PR vào main. Đây là mô tả local theo PR template, không
phải bằng chứng commit/push/reviewer/CI đã có. Không stage ba tài liệu local được bảo vệ.
Vòng này đã kiểm tra read-only remote dev vẫn cùng nền `4019ddb`.
[Danh sách diff](MVP_CHANGESET.md) gồm
141 file của MVP và validation. Staged snapshot dành review toàn bộ PR; chưa tạo commit.
Sau khi tách commit thực tế vẫn phải kiểm tra lại staged diff/secrets và từng trạng thái code.

## 📌 Tóm tắt thay đổi (Summary)

Backend trước đó mới có public rooms, private upload và OCR entry point. Thêm prototype
account/profile/role, owner listing versions/media/archive, admin moderation/verification,
private proof files và contract review queue/history/deletion. Worker dùng lease/token
fencing, bounded retry, provider-independent AI contract và mock được ghi rõ.

Optional pure OCR adapter dùng lại orchestrator đã merge, cache extraction qua regeneration
và chặn legacy persistence khi bật review jobs. Thêm app-only logical restore/tombstone drill
và năm response HTTP synthetic đã lọc. Gemini/RAG/LLM thật và full project restore chưa nghiệm thu.

Giữ code OCR dev đã merge; không đổi business logic upload cũ hoặc migration 0001/0002/0003.
Migration mới 0004–0011 chỉ đã thử local, chưa deploy cloud; vector draft giữ nguyên DRAFT.
Exact API/policy P items và rollout chưa được nhóm phê duyệt. Feature review/verification/
media mặc định tắt. Thêm full local HTTP harness và workspace PostgreSQL tùy chọn.
Recovery 0009 chỉ offline LOCAL, dry-run mặc định; claim/lease journal giữ unknown cleanup
conflicts để điều tra. Tách lỗi trusted resolver khỏi LLM schema regeneration, không đổi DTO.

## 🏷️ Loại thay đổi (Type of Change)

- [x] Feature: prototype Backend MVP, không mở rộng P1 chưa chọn/P2.
- [x] Bug fix: worker có private workspace root cấu hình được và safe failure diagnostics.
- [ ] Refactor toàn bộ kiến trúc.
- [x] Docs: API/AI handoff, migration/validation và giới hạn.
- [x] Test: hành vi thành công/thất bại, SQL/process và full HTTP local.
- [x] Chore / Config: env.example và workspace tùy chọn, không thêm runtime dependency.

## 🔗 Liên kết Task / Issue

- Issue: chưa được cung cấp, không tự tạo liên kết đóng issue.
- [MVP implementation](MVP_IMPLEMENTATION.md), [Frontend/AI handoff](MVP_FRONTEND_AI_HANDOFF.md),
  [kết quả mới nhất](MVP_VALIDATION_STATUS.md), [migration README](../../backend/migrations/README.md).
- Baseline: [API contract](../api/API_CONTRACT.md), [review P items](../api/REVIEW_API_PROPOSAL.md),
  [AI contract](../ai/AI_INTERFACE_CONTRACT.md). Các checkbox approval vẫn chưa đánh dấu.

## 🧪 Cách kiểm thử thay đổi (How to Test)

1. Từ backend: đặt PYTHON_DOTENV_DISABLED=1, chạy pytest, Ruff app/scripts và pip check;
   git diff --check. Quan sát mới nhất: **548 passed**, Ruff/pip check đạt, một warning cũ.
2. Với Docker local riêng: `python -m scripts.test_local_mvp_http --run`, **70 assertion
   có tên đạt**, gồm GoTrue/REST/Storage thật, ownership/admin, upload ba loại, compensation,
   concurrent idempotency/lease/token, 429 slot và xóa source/derived artifact synthetic.
   Thêm multi-record sort/tie-break/pagination/filter, CORS và HTTP validation envelope.
3. Harness chạy chuỗi 0001–0009 trên full Auth và 19 file bootstrap + migration/smoke/vector
   regression trong DB disposable thứ hai. Smoke rollback; fixture HTTP commit rồi dọn stack.
   Offline recovery cover claim đồng thời, crash sau remove, rerun và object/metadata consistency.
4. Xem validation status cho giới hạn: không gọi AI thật, cloud, nhiều instance hoặc nghiệm
   thu backup/retention. Chưa có GitHub CI cho thay đổi này; không dùng CI HEAD cũ để đánh dấu.

## ✅ Checklist trước khi yêu cầu Review

- [x] Giữ router/schema/service/repository; thay đổi Git local ngoài phạm vi được bảo vệ.
- [ ] Linter và type check cục bộ: Ruff đã đạt, chưa chạy type checker riêng.
- [ ] Secret/staged review cuối trước commit: phải scan đúng file staged, không .env/cache/keys.
- [x] Unit/process và integration local thành công/thất bại có bằng chứng, phân loại riêng.
- [ ] GitHub Actions của commit mới đã xanh — chưa có commit/push.
- [x] Tài liệu API/database và các P items/giới hạn được cập nhật.
- [ ] Trưởng nhóm/AI/Frontend duyệt chính sách/schema/migration và phạm vi P1.

## Phạm vi commit đề xuất, chưa thực thi

Kế hoạch mới nhất có bảy nhóm/thứ tự và file membership tại
[MVP_COMMIT_PLAN](MVP_COMMIT_PLAN.md). Các nhóm dưới đây là lịch sử phân chia review;
không dùng chúng làm lệnh stage hoặc cam kết từng commit trung gian đã được test.

1. `feat(backend): add owner listing and account APIs` — account/listing/moderation/contact,
   0004, bounded projection 0008 và các tests liên quan.
2. `feat(backend): add contract review lifecycle and worker` — 0005, schemas/adapter/worker,
   workspace/deletion safeguards, tests và schema artifact.
3. `feat(backend): add private verification and listing media` — 0006/0007, shared file
   validation/admission, private endpoints và tests.
4. `test(backend): validate MVP against isolated local Supabase` — harness/guards, env/docs,
   OpenAPI, PostgreSQL workspace và PR notes.
5. `fix(backend): reconcile interrupted local uploads safely` — 0009, recovery CLI/worker/
   tests/smoke, harness extension và runbook. Tách resolver schema classification với regression
   tests thành commit fix riêng khi thực hiện staging theo hunk; không stage bản cũ của helper.

Đây là cách chia review, không phải lệnh stage/cherry-pick tự động: shared imports và router
có dependencies giữa các nhóm. Mỗi commit được tách thực tế phải import/test được; review
toàn bộ thứ tự migration. Chuỗi áp dụng là 0001→0009, không đưa draft vector vào deploy.
Trước commit: soát cả untracked, stage riêng file task, kiểm tra staged diff/secrets; không
git add ., không ba file BACKEND_GUIDE/ROOMS_API/TEST_ACCOUNT_LOGIN. Sau khi được phép
commit/push bình thường, tạo Draft PR vào dev theo template; không force push/merge.

## Final integration audit 2026-10-29

Kết quả mới nhất: **548 pytest**, **70 assertion local**, OCR adapter + app-only restore và
OpenAPI audit. Xem [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md) cho scope, bằng chứng,
legacy-mode guard và các blocker còn lại. Không suy ra Gemini/cloud/production đã đạt.

## Delta pre-PR audit (chưa có CI GitHub cho staged code)

[Audit fixes](MVP_AUDIT_FIXES.md): private upload journal + OS lock recovery, durable execution
barrier và late-activation tombstone, owner media reload/reattach, reject mock trong real mode,
commit/migration dependency order. 0010 bắt buộc dừng/drain workers v1 trước rollout v2.
Không coi local integration là cloud/production-ready. Kết quả cuối tại MVP_VALIDATION_STATUS.
