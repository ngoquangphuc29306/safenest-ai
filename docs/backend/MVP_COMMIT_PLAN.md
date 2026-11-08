# Kế hoạch sáu commit local — đã được người dùng phê duyệt

Source `feat/backend-mvp-completion-dev` -> target PR `dev`; base `4019ddb58aec9ca966135182399e4276639d4e71`.
Người dùng duyệt ngày 2026-10-29; chỉ tạo commit local, chưa cho phép push/PR/merge/cloud.
Shared operations đứng trước các module sử dụng; owner API đi cùng 0008, owner media đi cùng 0011.
Routing/middleware mới chỉ được nối ở commit 6. Thứ tự migration: 0004 -> 0005 -> 0006 -> 0007 -> 0008 -> 0009 -> 0010 -> 0011.
Các bản sao tích lũy đã đạt import/Ruff/pytest trước khi duyệt; trạng thái commit thực được kiểm thử trong khi tạo chuỗi.
Không suy ra production/cloud-ready hoặc GitHub CI xanh từ test local. Migration 0010 cần dừng/drain worker v1 trước rollout.

## 1. `feat(backend): add shared upload and workspace safeguards` (24 files)

- `backend/.env.example`
- `backend/app/api/file_responses.py`
- `backend/app/core/config.py`
- `backend/app/core/errors.py`
- `backend/app/core/private_file_config.py`
- `backend/app/core/review_config.py`
- `backend/app/integrations/contract_files.py`
- `backend/app/integrations/contract_multipart.py`
- `backend/app/integrations/supabase/contract_storage.py`
- `backend/app/integrations/supabase/private_files.py`
- `backend/app/middleware/http_safety.py`
- `backend/app/schemas/contracts.py`
- `backend/app/schemas/private_files.py`
- `backend/app/services/contracts.py`
- `backend/app/services/operations.py`
- `backend/app/services/private_files.py`
- `backend/app/tests/conftest.py`
- `backend/app/tests/test_journal_workspaces.py`
- `backend/app/tests/test_private_file_storage.py`
- `backend/app/tests/test_worker_storage.py`
- `backend/app/workers/__init__.py`
- `backend/app/workers/journal_workspaces.py`
- `backend/app/workers/workspaces.py`
- `backend/pyproject.toml`

## 2. `feat(backend): add account and listing database foundation` (13 files)

- `backend/app/api/v1/endpoints/accounts.py`
- `backend/app/api/v1/endpoints/contacts.py`
- `backend/app/repositories/accounts.py`
- `backend/app/repositories/contacts.py`
- `backend/app/repositories/listings.py`
- `backend/app/schemas/accounts.py`
- `backend/app/schemas/contacts.py`
- `backend/app/schemas/listings.py`
- `backend/app/services/accounts.py`
- `backend/app/services/contacts.py`
- `backend/migrations/0004_account_listing_api.sql`
- `backend/migrations/tests/0004_account_listing_api_smoke.sql`
- `backend/migrations/tests/bootstrap_minimal_supabase.sql`

## 3. `feat(backend): add contract review and OCR adapter modules` (23 files)

- `backend/app/api/v1/endpoints/reviews.py`
- `backend/app/integrations/ai/adapter.py`
- `backend/app/integrations/ai/extraction_adapter.py`
- `backend/app/integrations/ai/extraction_evidence.py`
- `backend/app/integrations/ai/factory.py`
- `backend/app/repositories/legal_corpus.py`
- `backend/app/repositories/reviews.py`
- `backend/app/schemas/reviews.py`
- `backend/app/services/extractions.py`
- `backend/app/services/review_reports.py`
- `backend/app/services/reviews.py`
- `backend/app/tests/test_ai_factory.py`
- `backend/app/tests/test_ai_workspaces.py`
- `backend/app/tests/test_exported_ai_schema.py`
- `backend/app/tests/test_extraction_review_bridge.py`
- `backend/app/tests/test_legal_corpus.py`
- `backend/app/tests/test_ocr_review_adapter.py`
- `backend/app/tests/test_review_models.py`
- `backend/app/workers/bounded_ai.py`
- `backend/migrations/0005_contract_review_lifecycle.sql`
- `backend/migrations/tests/0005_contract_review_lifecycle_smoke.sql`
- `backend/scripts/export_ai_schema.py`
- `docs/ai/schemas/contract_review-1.0.json`

## 4. `feat(backend): add listing management and verification modules` (14 files)

- `backend/app/api/private_files.py`
- `backend/app/api/v1/endpoints/listings.py`
- `backend/app/api/v1/endpoints/verifications.py`
- `backend/app/repositories/verifications.py`
- `backend/app/schemas/listing_media.py`
- `backend/app/schemas/verifications.py`
- `backend/app/services/listings.py`
- `backend/app/services/verifications.py`
- `backend/migrations/0006_landlord_verification.sql`
- `backend/migrations/0007_listing_media_archive.sql`
- `backend/migrations/0008_bounded_listing_reads.sql`
- `backend/migrations/tests/0006_landlord_verification_smoke.sql`
- `backend/migrations/tests/0007_listing_media_archive_smoke.sql`
- `backend/migrations/tests/0008_bounded_listing_reads_smoke.sql`

## 5. `feat(backend): add fenced workers and private media recovery` (18 files)

- `backend/app/api/v1/endpoints/listing_media.py`
- `backend/app/repositories/listing_media.py`
- `backend/app/services/listing_media.py`
- `backend/app/tests/test_contract_worker.py`
- `backend/app/tests/test_upload_recovery.py`
- `backend/app/tests/test_worker_entrypoint.py`
- `backend/app/workers/contracts.py`
- `backend/app/workers/upload_recovery.py`
- `backend/migrations/0009_upload_recovery.sql`
- `backend/migrations/0010_review_execution_barrier.sql`
- `backend/migrations/0011_owner_media_identifiers.sql`
- `backend/migrations/tests/0009_upload_recovery_smoke.sql`
- `backend/migrations/tests/0010_review_execution_barrier_smoke.sql`
- `backend/migrations/tests/0011_owner_media_identifiers_smoke.sql`
- `backend/scripts/recover_ai_workspaces.py`
- `backend/scripts/recover_pending_uploads.py`
- `backend/scripts/recover_upload_workspaces.py`
- `backend/scripts/run_contract_worker.py`

## 6. `feat(backend): wire MVP APIs with integration tests and handoff` (49 files)

- `README.md`
- `SafeNest-PostgreSQL.code-workspace`
- `backend/app/api/v1/router.py`
- `backend/app/main.py`
- `backend/app/middleware/rate_limit.py`
- `backend/app/tests/test_accounts_listings.py`
- `backend/app/tests/test_contacts.py`
- `backend/app/tests/test_cors.py`
- `backend/app/tests/test_http_safety.py`
- `backend/app/tests/test_listing_media.py`
- `backend/app/tests/test_local_api_examples.py`
- `backend/app/tests/test_local_check_guard.py`
- `backend/app/tests/test_local_http_guard.py`
- `backend/app/tests/test_local_restore_guard.py`
- `backend/app/tests/test_mvp_openapi.py`
- `backend/app/tests/test_private_file_cancellation.py`
- `backend/app/tests/test_rate_limit.py`
- `backend/app/tests/test_review_lifecycle.py`
- `backend/app/tests/test_verifications.py`
- `backend/migrations/README.md`
- `backend/scripts/export_openapi.py`
- `backend/scripts/local_api_examples.py`
- `backend/scripts/local_mvp_stack.py`
- `backend/scripts/local_ocr_worker_fixture.py`
- `backend/scripts/local_restore_drill.py`
- `backend/scripts/local_worker_fault_fixture.py`
- `backend/scripts/test_local_lifecycle_concurrency.py`
- `backend/scripts/test_local_mvp_http.py`
- `docs/ai/AI_INTERFACE_CONTRACT.md`
- `docs/api/API_CONTRACT.md`
- `docs/api/FRONTEND_API_INTEGRATION.md`
- `docs/api/REVIEW_API_PROPOSAL.md`
- `docs/api/examples/backend-local.synthetic.json`
- `docs/api/schemas/backend-mvp.openapi.json`
- `docs/architecture/DATABASE.md`
- `docs/architecture/SYSTEM_ARCHITECTURE.md`
- `docs/backend/LEGAL_VECTOR_STORAGE.md`
- `docs/backend/MVP_AUDIT_FIXES.md`
- `docs/backend/MVP_CHANGESET.md`
- `docs/backend/MVP_COMMIT_PLAN.md`
- `docs/backend/MVP_FINAL_HANDOFF.md`
- `docs/backend/MVP_FRONTEND_AI_HANDOFF.md`
- `docs/backend/MVP_IMPLEMENTATION.md`
- `docs/backend/MVP_INTEGRATION_AUDIT.md`
- `docs/backend/MVP_LOCAL_VALIDATION.md`
- `docs/backend/MVP_PR_DRAFT.md`
- `docs/backend/MVP_RECOVERY_RUNBOOK.md`
- `docs/backend/MVP_VALIDATION_STATUS.md`
- `docs/backend/VS_CODE_DIAGNOSTICS.md`

---

## Phụ lục lịch sử — giữ nguyên kế hoạch cũ

Bản nháp tám nhóm dưới đây được giữ nguyên toàn bộ để bảo toàn nội dung snapshot ban đầu. Khi thực hiện, dùng phân chia sáu commit đã duyệt ở trên.

# Kế hoạch commit theo dependency — chưa thực hiện commit

Source `feat/backend-mvp-completion-dev` → target `dev`, nền `4019ddb`.
Index dùng review toàn PR, không đồng nghĩa duyệt commit/push. Không dùng `git add .`.
Giữ nguyên ba tài liệu local bảo vệ ở repository gốc, không đưa .env/cache/fixture vào Git.

Thứ tự được sửa sau audit: **0004 → 0005 → 0006/0007 → 0008 → 0009 → 0010 → 0011**.
0001–0003 đã có ở nền; vector draft là nhánh riêng. Không đặt 0008 vào accounts trước 0007.
Không chạy SQL theo suy đoán từ tên commit; kiểm tra catalog/migration ledger trước triển khai.
0010 yêu cầu drain worker v1 và rollout v2 như [MVP_AUDIT_FIXES](MVP_AUDIT_FIXES.md).

**Chưa dựng hoặc chạy test từng commit trung gian.** Hiện chỉ kiểm thử trạng thái kết hợp cuối.
Các endpoint/RPC chưa đủ schema không được bật giữa chuỗi; registration main/router để bước 7.
Nếu khi tách hunk phát hiện import/runtime dependency thiếu, gộp các bước liên quan hoặc điều
chỉnh hunk rồi chạy test tại chính commit đó; không bỏ test để ép mỗi commit độc lập.
Smoke SQL lịch sử chạy ở schema version tương ứng trong local harness, rồi mới protocol 0010.

Danh sách file dưới đây là phân chia đề xuất có chủ đích, chưa là lệnh commit. Smoke/tests và
artifact đưa cùng bước 7; khi thực hiện, cân nhắc đưa test feature vào cùng commit nếu module
đã đủ dependency và có thể kiểm chứng. Không tuyên bố intermediate commits CI xanh.

## 1. Shared private workspace, configuration and upload safeguards (18 files)

- `backend/.env.example`
- `backend/app/api/file_responses.py`
- `backend/app/core/config.py`
- `backend/app/core/errors.py`
- `backend/app/core/private_file_config.py`
- `backend/app/core/review_config.py`
- `backend/app/integrations/contract_files.py`
- `backend/app/integrations/contract_multipart.py`
- `backend/app/integrations/supabase/private_files.py`
- `backend/app/middleware/http_safety.py`
- `backend/app/middleware/rate_limit.py`
- `backend/app/schemas/private_files.py`
- `backend/app/services/contracts.py`
- `backend/app/services/private_files.py`
- `backend/app/workers/__init__.py`
- `backend/app/workers/journal_workspaces.py`
- `backend/app/workers/workspaces.py`
- `backend/pyproject.toml`

## 2. Accounts/listings/contact modules + migration 0004 (13 files)

- `backend/app/api/v1/endpoints/accounts.py`
- `backend/app/api/v1/endpoints/contacts.py`
- `backend/app/api/v1/endpoints/listings.py`
- `backend/app/repositories/accounts.py`
- `backend/app/repositories/contacts.py`
- `backend/app/repositories/listings.py`
- `backend/app/schemas/accounts.py`
- `backend/app/schemas/contacts.py`
- `backend/app/schemas/listings.py`
- `backend/app/services/accounts.py`
- `backend/app/services/contacts.py`
- `backend/app/services/listings.py`
- `backend/migrations/0004_account_listing_api.sql`

## 3. Review DTO/services and OCR adapter + migration 0005 (16 files)

- `backend/app/api/v1/endpoints/reviews.py`
- `backend/app/integrations/ai/adapter.py`
- `backend/app/integrations/ai/extraction_adapter.py`
- `backend/app/integrations/ai/extraction_evidence.py`
- `backend/app/integrations/ai/factory.py`
- `backend/app/integrations/supabase/contract_storage.py`
- `backend/app/repositories/legal_corpus.py`
- `backend/app/repositories/reviews.py`
- `backend/app/schemas/contracts.py`
- `backend/app/schemas/reviews.py`
- `backend/app/services/extractions.py`
- `backend/app/services/operations.py`
- `backend/app/services/review_reports.py`
- `backend/app/services/reviews.py`
- `backend/app/workers/bounded_ai.py`
- `backend/migrations/0005_contract_review_lifecycle.sql`

## 4. Verification/moderation/media modules + migrations 0006/0007 (11 files)

- `backend/app/api/private_files.py`
- `backend/app/api/v1/endpoints/listing_media.py`
- `backend/app/api/v1/endpoints/verifications.py`
- `backend/app/repositories/listing_media.py`
- `backend/app/repositories/verifications.py`
- `backend/app/schemas/listing_media.py`
- `backend/app/schemas/verifications.py`
- `backend/app/services/listing_media.py`
- `backend/app/services/verifications.py`
- `backend/migrations/0006_landlord_verification.sql`
- `backend/migrations/0007_listing_media_archive.sql`

## 5. Bounded owner reads + migration 0008 (1 files)

- `backend/migrations/0008_bounded_listing_reads.sql`

## 6. Recovery, worker execution v2 and owner media IDs + migrations 0009/0010/0011 (9 files)

- `backend/app/workers/contracts.py`
- `backend/app/workers/upload_recovery.py`
- `backend/migrations/0009_upload_recovery.sql`
- `backend/migrations/0010_review_execution_barrier.sql`
- `backend/migrations/0011_owner_media_identifiers.sql`
- `backend/scripts/recover_ai_workspaces.py`
- `backend/scripts/recover_pending_uploads.py`
- `backend/scripts/recover_upload_workspaces.py`
- `backend/scripts/run_contract_worker.py`

## 7. Application wiring, regression/integration tests and public artifacts (51 files)

- `backend/app/api/v1/router.py`
- `backend/app/main.py`
- `backend/app/tests/conftest.py`
- `backend/app/tests/test_accounts_listings.py`
- `backend/app/tests/test_ai_factory.py`
- `backend/app/tests/test_ai_workspaces.py`
- `backend/app/tests/test_contacts.py`
- `backend/app/tests/test_contract_worker.py`
- `backend/app/tests/test_cors.py`
- `backend/app/tests/test_exported_ai_schema.py`
- `backend/app/tests/test_extraction_review_bridge.py`
- `backend/app/tests/test_http_safety.py`
- `backend/app/tests/test_journal_workspaces.py`
- `backend/app/tests/test_legal_corpus.py`
- `backend/app/tests/test_listing_media.py`
- `backend/app/tests/test_local_api_examples.py`
- `backend/app/tests/test_local_check_guard.py`
- `backend/app/tests/test_local_http_guard.py`
- `backend/app/tests/test_local_restore_guard.py`
- `backend/app/tests/test_mvp_openapi.py`
- `backend/app/tests/test_ocr_review_adapter.py`
- `backend/app/tests/test_private_file_cancellation.py`
- `backend/app/tests/test_private_file_storage.py`
- `backend/app/tests/test_rate_limit.py`
- `backend/app/tests/test_review_lifecycle.py`
- `backend/app/tests/test_review_models.py`
- `backend/app/tests/test_upload_recovery.py`
- `backend/app/tests/test_verifications.py`
- `backend/app/tests/test_worker_entrypoint.py`
- `backend/app/tests/test_worker_storage.py`
- `backend/migrations/tests/0004_account_listing_api_smoke.sql`
- `backend/migrations/tests/0005_contract_review_lifecycle_smoke.sql`
- `backend/migrations/tests/0006_landlord_verification_smoke.sql`
- `backend/migrations/tests/0007_listing_media_archive_smoke.sql`
- `backend/migrations/tests/0008_bounded_listing_reads_smoke.sql`
- `backend/migrations/tests/0009_upload_recovery_smoke.sql`
- `backend/migrations/tests/0010_review_execution_barrier_smoke.sql`
- `backend/migrations/tests/0011_owner_media_identifiers_smoke.sql`
- `backend/migrations/tests/bootstrap_minimal_supabase.sql`
- `backend/scripts/export_ai_schema.py`
- `backend/scripts/export_openapi.py`
- `backend/scripts/local_api_examples.py`
- `backend/scripts/local_mvp_stack.py`
- `backend/scripts/local_ocr_worker_fixture.py`
- `backend/scripts/local_restore_drill.py`
- `backend/scripts/local_worker_fault_fixture.py`
- `backend/scripts/test_local_lifecycle_concurrency.py`
- `backend/scripts/test_local_mvp_http.py`
- `docs/ai/schemas/contract_review-1.0.json`
- `docs/api/examples/backend-local.synthetic.json`
- `docs/api/schemas/backend-mvp.openapi.json`

## 8. Documentation and optional PostgreSQL workspace (22 files)

- `README.md`
- `SafeNest-PostgreSQL.code-workspace`
- `backend/migrations/README.md`
- `docs/ai/AI_INTERFACE_CONTRACT.md`
- `docs/api/API_CONTRACT.md`
- `docs/api/FRONTEND_API_INTEGRATION.md`
- `docs/api/REVIEW_API_PROPOSAL.md`
- `docs/architecture/DATABASE.md`
- `docs/architecture/SYSTEM_ARCHITECTURE.md`
- `docs/backend/LEGAL_VECTOR_STORAGE.md`
- `docs/backend/MVP_AUDIT_FIXES.md`
- `docs/backend/MVP_CHANGESET.md`
- `docs/backend/MVP_COMMIT_PLAN.md`
- `docs/backend/MVP_FINAL_HANDOFF.md`
- `docs/backend/MVP_FRONTEND_AI_HANDOFF.md`
- `docs/backend/MVP_IMPLEMENTATION.md`
- `docs/backend/MVP_INTEGRATION_AUDIT.md`
- `docs/backend/MVP_LOCAL_VALIDATION.md`
- `docs/backend/MVP_PR_DRAFT.md`
- `docs/backend/MVP_RECOVERY_RUNBOOK.md`
- `docs/backend/MVP_VALIDATION_STATUS.md`
- `docs/backend/VS_CODE_DIAGNOSTICS.md`
