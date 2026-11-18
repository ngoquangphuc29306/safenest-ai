# GAP-04 Admin Listing Moderation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An `admin` (including an account whose only role is `admin`) can review submitted listing versions with their photos and approve, request more info, or reject them inside the app.

**Architecture:** Two batches. **B3a (backend):** one read-only `SECURITY DEFINER` SQL function (migration `0020`) + one admin image endpoint reusing `ListingMediaService`. **B3b (frontend):** `adminApi.ts`, an `admin-moderation` screen with its own sign-out, a role-aware navigation change, and an Account entry. Existing moderation endpoints are reused unchanged.

**Tech Stack:** FastAPI + Supabase RPC (PostgreSQL), pytest, ruff; React + TypeScript, `node --test`, mocked `playwright-cli` checks.

**Spec:** `docs/superpowers/specs/2026-11-18-listing-visibility-moderation-design.md` (Part B)

## Global Constraints
- **Approval gate:** B3a does not start until the owner explicitly approves design Part B §B3 (function body and endpoint) — design Q2. Applying 0020 to Supabase Cloud needs a **second**, separate approval (Task 6).
- Authorization only on the backend: `require_admin` (FastAPI, `accounts.py:46`) **and** `safenest_private.require_app_role(p_actor_id,'admin')` (SQL). Actor always from the verified JWT. The frontend guard is UX only.
- Migration: new file `backend/migrations/0020_admin_listing_version_image.sql` only; never edit 0001–0019; function only — no table, RLS, policy or table-grant change; `STABLE SECURITY DEFINER SET search_path=''`; no dynamic SQL; constraints exactly as design §B3 (admin check first; `v.status <> 'draft'`; `i.listing_version_id = v.id`; `m.listing_id = v.listing_id`; `m.upload_status = 'ready'`; `P0002` for every not-found case).
- Reason text 1–200 chars after trim (`schemas/listings.py:12`), required for `rejected`/`needs_more_info`.
- Navigation table = design §B4 verbatim.
- Copy (pending owner approval): `Kiểm duyệt tin đăng`, `Duyệt`, `Yêu cầu bổ sung`, `Từ chối`, `Đăng xuất`, `Về ứng dụng`, `Tin này đã được xử lý bởi người khác.`, `Tài khoản không có quyền quản trị.`, `Duyệt không làm tin hiển thị nếu chủ trọ đang ẩn tin.`
- Backend commands from `backend/` with `$env:PYTHON_DOTENV_DISABLED='1'` and `.\.venv\Scripts\python.exe` (AGENTS.md). Windows ACL failures in private-file tests are a known environment issue: record, never weaken checks.
- Branches/worktrees: `feat/admin-image-endpoint` (B3a), `feat/admin-moderation-ui` (B3b, from `dev` after B0 and B3a are merged; rebase on `dev` after B2 merges because both touch `landlordApi.ts`). Draft PRs on owner request only.

## Execution & Review Protocol (subagent-driven)
- Implementer per task; fresh code reviewer after each task.
- **Independent security review (mandatory, separate subagent, e.g. `agent-skills:security-auditor`)**:
  - after Task 2 (migration + endpoint) — scope: privilege escalation, cross-version/cross-listing reads, `SECURITY DEFINER` hygiene (`search_path`, grants, no dynamic SQL), error-oracle differences, header safety, bytes downloaded before identity checks;
  - after Task 5 — scope: guard cannot be used to reach admin data without a 403 from the API; admin-only routing cannot expose tenant/landlord data; object URLs revoked.
  - A security finding blocks the batch until fixed or explicitly accepted by the owner.
- Whole-branch review per batch at the end.

## Review Focus
1. Image of version B requested under version A's URL → 404. → Task 1 smoke + Task 2 test.
2. The landlord who owns the listing calls the admin image URL → 403. → Task 2 test.
3. Two admins approve the same version → second gets 409; UI says it was handled and reloads. → Task 5 browser case.
4. Admin-only account signs in → lands on moderation, can sign out, never sees role selection. → Task 4 tests + Task 5 browser case.
5. Reason of 201 chars or whitespace-only → submit disabled; a bypassed 422 is shown safely. → Task 5 unit + browser.

---

## B3a — Backend

### Task 0a: Approval + baseline (no code)
- [ ] **Step 1:** Confirm in writing (PR/issue/chat quote) that the owner approved design §B3. Without it: stop.
- [ ] **Step 2:** Worktree `feat/admin-image-endpoint`; in `backend/` run the AGENTS.md checks (`pytest -v`, `ruff check app scripts check_supabase_connection.py diagnose_supabase_storage.py`, `pip check`). Record pass/fail counts and the list of known environment failures — the baseline that Task 2 is compared against.

### Task 1: Migration 0020 + static contract test + SQL smoke

**Files:**
- Create: `backend/migrations/0020_admin_listing_version_image.sql`
- Create: `backend/migrations/tests/0020_admin_listing_version_image_smoke.sql`
- Create: `backend/app/tests/test_migration_0020_admin_image.py` (pattern: `test_migration_0019_contract.py`)

**Interfaces:**
- Produces: `public.get_admin_listing_version_image(p_actor_id uuid, p_version_id uuid, p_image_id uuid) RETURNS jsonb` = `safenest_private.listing_file_projection(m)`; `42501` not admin; `P0002` otherwise not found.

- [ ] **Step 1: Write the static test**: file exists; contains `SECURITY DEFINER`, `SET search_path=''`, `STABLE`; `require_app_role(p_actor_id,'admin')` appears **before** the first `FROM public.`; contains `v.status<>'draft'` (whitespace-insensitive), `i.listing_version_id=v.id`, `m.listing_id=v.listing_id`, `upload_status='ready'`, the exact `REVOKE ALL ON FUNCTION public.get_admin_listing_version_image(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role` and `GRANT EXECUTE … TO service_role`; contains none of `EXECUTE format`, `EXECUTE '`, `CREATE POLICY`, `ALTER TABLE`, `DROP `, `GRANT SELECT`, `GRANT INSERT`, `GRANT UPDATE`, `GRANT DELETE`.
- [ ] **Step 2: Run** `.\.venv\Scripts\python.exe -m pytest app/tests/test_migration_0020_admin_image.py -v`. Expected: FAIL.
- [ ] **Step 3: Write the migration** (model: `get_public_room_image`, `0007…:114-124`) and the smoke covering: admin reads; landlord owner `42501`; tenant `42501`; version B image via version A `P0002`; draft version `P0002`; media of another listing with the same `storage_path` `P0002`; `pending` media `P0002`; `has_function_privilege('anon'|'authenticated', 'public.get_admin_listing_version_image(uuid,uuid,uuid)', 'EXECUTE')` is false.
- [ ] **Step 4: Run** the static test (PASS). If a local Postgres per `docs/backend/AI_INTEGRATION_PHASE3H4_2_LOCAL_DB_VALIDATION.md` exists: `bootstrap_minimal_supabase.sql`, 0001–0020, then the smoke (all assertions pass). Otherwise record "SQL smoke not run — local DB unavailable" (the batch can still proceed to review, but Task 6 requires the smoke to have run somewhere).
- [ ] **Step 5: Commit** → `feat(db): admin read of a submitted version image (0020)`. **Review gate.**

### Task 2: Admin image endpoint

**Files:**
- Modify: `backend/app/services/listing_media.py:88-115` (new method)
- Modify: `backend/app/api/v1/endpoints/listing_media.py` (new route; router already depends on `require_listing_media_enabled`)
- Modify: `docs/api/API_CONTRACT.md:116-119` (one line under admin)
- Test: `backend/app/tests/test_listing_media.py`; `backend/app/tests/test_mvp_openapi.py` if it pins routes

**Interfaces:**
- Consumes: Task 1.
- Produces: `ListingMediaService.admin_content(actor: UUID, version_id: UUID, image_id: UUID) -> tuple[StoredFile, bytes]`; `GET /api/v1/admin/listing-versions/{version_id}/images/{image_id}/content` → 200 bytes, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Content-Type` from the checked projection.

- [ ] **Step 1: Write failing tests** (mock repository/storage like existing tests): admin → 200 + bytes + both headers; RPC receives `p_actor_id` from the token and `p_version_id`/`p_image_id` from the path, nothing else; non-admin (landlord owner, tenant) → 403 **with zero RPC/storage calls**; RPC `P0002` → 404 `RESOURCE_NOT_ACCESSIBLE`; projection with wrong path shape / content type / size 5242881 / `upload_status != 'ready'` → safe 5xx-class error and **no storage download call**; media flag off → 503 `FEATURE_NOT_ENABLED`; non-UUID path params → 422.
- [ ] **Step 2: Run** `.\.venv\Scripts\python.exe -m pytest app/tests/test_listing_media.py -v -k admin`. Expected: FAIL.
- [ ] **Step 3: Implement** `admin_content` via `self.repository.command("get_admin_listing_version_image", actor, p_version_id=…, p_image_id=…)` with the same identity checks as `content()` (path check uses `row.owner_id`, `row.resource_id`, `row.file_id`); download only after checks. Route with `Annotated[UUID, Depends(require_admin)]`, response like `public_image` (`listing_media.py:92-98`).
- [ ] **Step 4: Run** AGENTS.md backend checks + `git diff --check`. Expected: new tests pass; other results identical to the Task 0a baseline.
- [ ] **Step 5: Commit** → `feat(api): admin image content for submitted listing versions`. **Review gate**, then **independent security review** (protocol above).

## B3b — Frontend (after B0 and B3a merged and owner Q5 approved; the image request is mocked in checks; B2 is needed only for the real-backend check in Task 6)

### Task 0b: Baseline (no code)
- [ ] Worktree `feat/admin-moderation-ui`; `npm ci`; `npm test`, `npm run lint`, `npm run build`. Gate: `fail 0`, 2 skipped, lint 0 errors, build exit 0.

### Task 3: `adminApi.ts`

**Files:**
- Create: `frontend/src/lib/api/adminApi.ts`
- Modify: `frontend/src/lib/api/landlordApi.ts` (export the version parser as `parseManagedVersion`)
- Test: `frontend/tests/lib/admin-api.test.ts`

**Interfaces:**
- Produces: `createAdminApi(getToken, client?)` with `listPendingVersions(offset: number, signal?) → { items: ModerationQueueItem[]; hasMore: boolean }` (`limit=20`, `status=pending_review`); `getVersion(versionId, signal?) → ManagedVersion`; `moderate(versionId, decision: 'approved' | 'rejected' | 'needs_more_info', reason: string | null, signal?) → void` (body `{decision}` or `{decision, reason}`); `getVersionImageBlob(versionId, imageId, signal?) → Blob`. `ModerationQueueItem = { id: string; listing_id: string; version_number: number; status: string; title: string; submitted_at: string | null }`.

- [ ] **Step 1: Write failing tests**: exact URLs/methods/query; bearer header; 401 without token and no request; non-UUID ids → `TypeError`, no request; `moderate(id,'approved',null)` body exactly `{"decision":"approved"}`; `rejected`/`needs_more_info` with `null` or blank reason → `TypeError` before any request; malformed queue items → `invalid_response`; 409/403/422 keep `status` and `code`.
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/admin-api.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** following `createLandlordApi` (`landlordApi.ts:189-238`).
- [ ] **Step 4: Run** it and `tests/lib/landlord-api.test.ts`. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(admin): moderation API client`. **Review gate.**

### Task 4: Role-aware navigation for `admin-moderation`

**Files:**
- Modify: `frontend/src/app/navigation.ts:9-30,66-119`
- Test: `frontend/tests/lib/navigation.test.ts` (**replace** the assertion at `:44` "admin alone is not a shell role" — intentional behavior change, design Q5)

**Interfaces:**
- Produces: `Screen` includes `'admin-moderation'`; `screenPaths['/admin/moderation'] = 'admin-moderation'`; `isAdminOnly(roles: readonly AppRole[]): boolean` (admin present, neither tenant nor landlord); `landingFor` unchanged for shell roles.

- [ ] **Step 1: Write failing tests** — one per row of design §B4 table: `['admin']` + `admin-moderation` → `admin-moderation`; `['admin']` + each of `home`, `safe-room`, `contracts`, `account`, `landlord-home`, `role-selection`, `login` → `admin-moderation`; `['tenant','admin']` + `admin-moderation` → `admin-moderation`; `['tenant','admin']` + `home` → `home`; `['tenant']` + `admin-moderation` → `safe-room`; `[]` + `admin-moderation` → `role-selection`; signed out (preview on and off) + `admin-moderation` → `onboarding`; `screenForPath('/admin/moderation') === 'admin-moderation'`. Update line 44 to expect `admin-moderation`.
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/navigation.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** in `resolveScreen`, after the account `error` check: `if (isAdminOnly(roles)) return withPath('admin-moderation')`; then, before `active === null`: `if (requested === 'admin-moderation') return withPath(roles.includes('admin') ? 'admin-moderation' : (active === null ? 'role-selection' : landingFor(roles, input.preferredRole)))`. Signed-out handling stays as is (`admin-moderation` is not in `PUBLIC_AUTH`, so production goes to `onboarding`; preview must not render it — App renders the admin screen only for a signed-in account with `admin`).
- [ ] **Step 4: Run** the file. Expected: PASS (all other existing navigation tests unchanged).
- [ ] **Step 5: Commit** → `feat(admin): role-aware routing for the moderation screen`. **Review gate.**

### Task 5: Moderation screen + wiring

**Files:**
- Create: `frontend/src/features/admin/AdminModerationScreen.tsx`, `frontend/src/features/admin/admin.css`
- Create: `frontend/src/features/admin/moderationForm.ts` (pure)
- Modify: `frontend/src/app/App.tsx` (render when `screen === 'admin-moderation'` and the ready account has `admin`; pass `signOut` and, if the account has a shell role, `onBackToApp = () => goTo(landingFor(roles, preferredRole))`)
- Modify: `frontend/src/features/account/AccountScreen.tsx` (entry `Kiểm duyệt tin đăng` only when `real` and roles include `admin`)
- Test: `frontend/tests/lib/moderation-form.test.ts`, `frontend/tests/browser/admin-moderation.check.js`

**Interfaces:**
- Consumes: Tasks 3–4.
- Produces: `canSubmit(decision, reason: string): boolean`; `moderationErrorText(error: unknown): string` (409 → `Tin này đã được xử lý bởi người khác.`; 403 → `Tài khoản không có quyền quản trị.`; else `describeLandlordError`).

- [ ] **Step 1: Unit tests (failing)**: `canSubmit('approved','')` true; `('rejected','  ')` false; 201-char reason false; 200-char true (counted after trim); `moderationErrorText` mapping.
- [ ] **Step 2: Browser check (failing)** with the mock preamble of `tenant-live.check.js`:
  - `/me` roles `['admin']`: sign-in lands on `/admin/moderation`; no role-selection; `Đăng xuất` signs out to onboarding.
  - queue of 2 items oldest first; detail shows fields, costs with `unknown` not rendered as 0, image `<img>` from the mocked admin image route; B-F6 hint visible.
  - approve → confirm → 204 → item gone; a second approve answered 409 → copy + queue reloaded.
  - reject: empty / whitespace / 201 chars → submit disabled.
  - `/me` roles `['tenant']`: navigating to `/admin/moderation` lands on `/safe-room`; **zero** requests to `/api/v1/admin/`.
  - `/me` roles `['tenant','admin']`: Account shows the entry; `Về ứng dụng` returns to `safe-room`.
  - leaving the detail revokes object URLs (`URL.revokeObjectURL` spy count = images shown).
  - 375 px: no horizontal overflow; all actions reachable by keyboard.
- [ ] **Step 3: Run** both. Expected: FAIL.
- [ ] **Step 4: Implement** the screen (queue → detail → actions; `window.confirm` before sending; `role="alert"` errors; header with `Đăng xuất` and optional `Về ứng dụng`), wire `App.tsx` and the Account entry.
- [ ] **Step 5: Run** unit + browser (Chromium, WebKit), `npm run lint`, `npx tsc -b`, `npm test`, `npm run build`, `route-guard.check.js`, `account-mobile.check.js`, `tenant-session.check.js`. Expected: all pass. Commit → `feat(admin): listing moderation screen`. **Review gate**, then **independent security review**, then whole-branch review.

### Task 6: Cloud rollout (owner-gated, no code)
- [ ] **Step 1:** Second explicit owner approval to apply 0020 to the named Supabase project. Precondition: the SQL smoke passed on a local DB (Task 1 step 4) or the owner explicitly accepts the risk in writing.
- [ ] **Step 2:** Confirm the project ref via non-sensitive metadata (AGENTS.md); apply 0020 through migration tooling; `list_migrations` shows it; no other migration applied.
- [ ] **Step 3:** Owner grants `admin` to a test account via documented SQL; approve one synthetic listing through the UI; record 204, the `listing_moderation_logs` row (read-only query, ids/action only), and that the listing becomes public only after the landlord shows it (GAP-03). Unobserved items stay `UNVERIFIED`.

## Rollback
B3b: revert PR (UI only). B3a: revert PR; if 0020 was applied, leave the function (read-only, service_role only) or drop it in a new migration `0021` — never edit 0020 after it is applied.
