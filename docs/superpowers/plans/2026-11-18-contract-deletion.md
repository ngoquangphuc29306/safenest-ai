# GAP-01 Contract Deletion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A signed-in user can request deletion of one of their contracts (and every report of it) from the History screen, using the existing `DELETE /api/v1/contracts/{id}`, with correct pagination and an operational runbook for failed physical deletion.

**Architecture:** Frontend-only plus one runbook section. One API method in `historyApi.ts`, pure helpers in a new `features/contracts/deletion.ts`, a `remove` operation in `useContractHistory`, and the live delete button on `SavedContractCard`. Backend, API contract and database are unchanged.

**Tech Stack:** React + TypeScript + Vite; `node --test --experimental-strip-types` (Node ≥ 22.6); mocked `playwright-cli` browser checks.

**Spec:** `docs/superpowers/specs/2026-11-18-contract-deletion-design.md`

## Global Constraints
- Batch **B1**. Branch `feat/contract-deletion-ui` from `dev` (after B0 is merged, so CI runs on the PR), in its own git worktree with its own `npm ci`. Draft PR only when the owner asks. No merge, deploy or push without owner request.
- No new dependency. No backend, migration, RLS or API contract change.
- Confirmation copy (pending owner approval): `Xóa “{fileName}”? Hợp đồng và mọi báo cáo phân tích sẽ bị xóa và không thể khôi phục. Nếu hợp đồng đang được phân tích, quá trình đó sẽ dừng.`
- Status copy after 202/404: `Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống.`
- No UI text may state that physical deletion has completed.
- Error copy: reuse `describeFailure` (`features/contract-review/useLiveReview.ts:22`); never show server messages, ids or file names in errors; never log them.

## Execution & Review Protocol (subagent-driven)
- One implementer subagent per task; after each task a **fresh reviewer subagent** checks the diff against this task's steps and the spec sections it cites, before the next task starts. Reviewer verdict and any fixes are recorded in the task checklist.
- After Task 4, a whole-branch review (`superpowers:requesting-code-review`). Security focus for the reviewer: token handling, no client-supplied owner, no sensitive data in errors/logs.
- Implementer briefs must list the exact files allowed to change (the task's **Files** block) and forbid commits outside them.

## Review Focus
1. Production build (`import.meta.env.DEV === false`): the button must exist; today `requestRemoval` returns early when not DEV (`SavedContractsScreen.tsx:51`). → Task 4 browser check runs with the preview off.
2. 404 must look like success. → Task 2 tests `isAlreadyGone`.
3. Rapid double tap → one request. → Task 3 guard + Task 4 browser case.
4. Delete then "Tải thêm" must not skip or duplicate a contract. → Task 3 pure merge tests + Task 4 browser case.
5. A page that arrives after a delete must not resurrect the deleted card. → Task 3 `mergePage` test with the `deleted` set.
6. Delete while "Tải thêm" is in flight (and "Tải thêm" while a delete is in flight): the two are mutually exclusive (design §8). → Task 3 pure guard tests + Task 4 browser cases `delete-during-load-more`, `load-more-during-delete`.

---

### Task 0: Worktree baseline (no code)
- [ ] **Step 1:** Create the worktree on `feat/contract-deletion-ui` from `dev`; in `frontend/` run `npm ci`.
- [ ] **Step 2:** Run `npm test` (script added by B0; if B0 is not merged yet, run `node --test --experimental-strip-types "tests/**/*.test.ts"`), `npm run lint`, `npm run build`.
- [ ] **Step 3:** Record the exact counts. Gate: `fail 0` (2 skipped by design). If anything fails, stop and report — do not start Task 1 on a red baseline.

### Task 1: `deleteContract` API method

**Files:**
- Modify: `frontend/src/lib/api/historyApi.ts:62-80`
- Test: `frontend/tests/lib/history-api.test.ts`

**Interfaces:**
- Produces: `historyApi.deleteContract(contractId: string, signal?: AbortSignal): Promise<{ deletionRequestId: string }>`; exported `parseDeletionAccepted(data: unknown): { deletionRequestId: string }`.

- [ ] **Step 1: Write failing tests** with the existing `backend()` helper:
  - `deleteContract sends DELETE with the bearer token and returns the request id` — respond `json({ deletion_request_id: R1, status_url: '/api/v1/deletion-requests/' + R1 }, 202)`; assert one call, `init.method === 'DELETE'`, URL ends `/api/v1/contracts/${C1}`, `authorization === 'Bearer T.o.k'`, no body, result `{ deletionRequestId: R1 }`.
  - `deleteContract refuses a non-UUID id without any request` — rejects with `TypeError`, `calls.length === 0`.
  - `deleteContract without a session is a 401 ApiError and sends nothing`.
  - `parseDeletionAccepted rejects a body without a UUID deletion_request_id` — `{}`, `{ deletion_request_id: 'x' }` → `kind === 'invalid_response'`.
  - `deleteContract keeps 404 RESOURCE_NOT_ACCESSIBLE as an ApiError` — `status === 404`, `code === 'RESOURCE_NOT_ACCESSIBLE'`.
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/history-api.test.ts` (from `frontend/`). Expected: new tests FAIL.
- [ ] **Step 3: Implement** in `historyApi.ts` (UUID check with `UUID`, `client.delete(...)`, parse with `record()`).
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(contracts): deleteContract client for DELETE /contracts/{id}`. **Review gate.**

### Task 2: Pure deletion helpers

**Files:**
- Create: `frontend/src/features/contracts/deletion.ts`
- Test: `frontend/tests/lib/contract-deletion.test.ts`

**Interfaces:**
- Produces: `isAlreadyGone(error: unknown): boolean` (true only for `ApiError` with `status === 404`); `deletionConfirmText(fileName: string): string`; `DELETION_ACCEPTED_TEXT: string` (both copies from Global Constraints, verbatim).

- [ ] **Step 1: Write failing tests**: `isAlreadyGone` true for 404; false for 401, 409, 429, 500, 503, `network`, `invalid_response`, plain `Error`, `undefined`; copies equal the Global Constraints strings exactly (and `DELETION_ACCEPTED_TEXT` does not contain `đã xóa xong` or `vĩnh viễn`).
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/contract-deletion.test.ts`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `deletion.ts`.
- [ ] **Step 4: Run** it. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(contracts): deletion copy and outcome helpers`. **Review gate.**

### Task 3: `remove` + pagination-safe merging in `useContractHistory`

**Files:**
- Modify: `frontend/src/features/contracts/deletion.ts` (add pure merge helper)
- Modify: `frontend/src/features/contracts/useContractHistory.ts`
- Test: `frontend/tests/lib/contract-deletion.test.ts`

**Interfaces:**
- Consumes: Task 1, Task 2.
- Produces:
  - `mergePage(current: SavedContractRecord[], incoming: SavedContractRecord[], deleted: ReadonlySet<string>, replace: boolean): SavedContractRecord[]` — `replace` → start from `[]`; drops ids in `deleted`; drops incoming ids already present.
  - `canStartDelete(state: { loadingMore: boolean; removing: ReadonlySet<string> }, id: string): boolean` — false when `loadingMore` or `removing.has(id)`.
  - `canLoadMore(state: { loading: boolean; loadingMore: boolean; hasMore: boolean; removing: ReadonlySet<string> }): boolean` — false when loading, loadingMore, `!hasMore`, or `removing.size > 0`.
  - Hook additionally returns `remove(contractId: string): Promise<void>`, `removing: ReadonlySet<string>`, `removeErrors: Readonly<Record<string, string>>`, `notice: string | null`, `canLoadMore: boolean`.

- [ ] **Step 1: Write failing tests** for `mergePage`: append without duplicates; replace; deleted id never returned even if the server sends it; order preserved (`created_at DESC` as given by the server). For the guards: `canStartDelete` false while `loadingMore`, false for an id already in `removing`, true for another id when not loading more; `canLoadMore` false while any delete is in flight, false when `!hasMore`, true otherwise.
- [ ] **Step 2: Run** the file. Expected: FAIL.
- [ ] **Step 3: Implement**: `mergePage`; in the hook use it in `load` (`useContractHistory.ts:52`); add a `deleted` ref (Set). `remove`: return without a request unless `canStartDelete(...)` (read `loadingMore`/`removing` from refs so a click in the same render as a state change is still guarded); `loadMore` returns without a request unless `canLoadMore(...)` (same ref rule); own `AbortController` per call (aborted on unmount, independent of the list controller); success or `isAlreadyGone` → add to `deleted`, drop the record, `loaded.current = Math.max(0, loaded.current - 1)`, `notice = DELETION_ACCEPTED_TEXT`, and on `isAlreadyGone` also `load(0)`; other error → `removeErrors[id] = describeFailure(error)`; clear `removeErrors[id]` when a new attempt starts; always remove id from `removing` in `finally`.
- [ ] **Step 4: Run** the file and `npx tsc -b`. Expected: PASS, no type errors.
- [ ] **Step 5: Commit** → `feat(contracts): remove a contract from the live history without breaking paging`. **Review gate.**

### Task 4: Delete button on the live card + browser check

**Files:**
- Modify: `frontend/src/features/contracts/SavedContractsScreen.tsx:43-110` and the screen's `live` prop type
- Modify: `frontend/src/features/contracts/LiveContractsScreen.tsx:10-21`
- Create: `frontend/tests/browser/contract-deletion.check.js`

**Interfaces:**
- Consumes: hook fields from Task 3.
- Produces: `live` prop gains `onDelete(contractId: string): void`, `removing`, `removeErrors`, `notice`.

- [ ] **Step 1: Write the browser check** (mock preamble copied from `tests/browser/tenant-live.check.js:1-20`; fake `GET /api/v1/me` tenant, `GET /api/v1/contracts` with **25** synthetic contracts paged by `limit/offset`, `GET …/reviews?limit=1`, `DELETE /api/v1/contracts/{id}` per case). Cases:
  - `delete-accepted`: accept dialog → 1 DELETE; card gone; `[role=status]` = status copy; reload → still gone.
  - `delete-dismissed`: dismiss → 0 DELETE; card present.
  - `delete-404`: card gone, no `[role=alert]`, list re-fetched from offset 0.
  - `delete-500`: card stays; in-card `[role=alert]` = `Dịch vụ tạm thời không khả dụng. Vui lòng thử lại sau.`; button usable again.
  - `delete-double-tap`: DELETE answered after 800 ms; two clicks → 1 DELETE.
  - `delete-then-load-more`: delete card #3, click "Tải thêm" → the request uses `offset=19`; 24 distinct cards shown, none missing.
  - `delete-during-load-more`: "Tải thêm" answered after 1500 ms; while it is pending, every delete button is `aria-disabled` and clicking one sends 0 DELETE (no dialog); after the page arrives, delete works.
  - `load-more-during-delete`: DELETE answered after 1500 ms; while pending, "Tải thêm" is `aria-disabled` and clicking it sends no list request; afterwards it requests `offset=19`.
  - `keyboard`: Tab to the button, Enter opens the dialog.
  - Widths 375 and 1280: `document.documentElement.scrollWidth <= innerWidth`.
- [ ] **Step 2: Run** with the dev server from the check header (`VITE_ENABLE_FRONTEND_PREVIEW=false …`, a free port; set `globalThis.LIVE_URL` if not 5182), `playwright-cli -s=gap01 open --browser=chrome` then `playwright-cli -s=gap01 run-code --filename=tests/browser/contract-deletion.check.js`. Expected: FAIL (`no delete button`). Close the session.
- [ ] **Step 3: Implement**: render the button when `live` is set (independent of `import.meta.env.DEV`); click → `window.confirm(deletionConfirmText(record.fileName))` → `live.onDelete(record.id)`; `aria-disabled` + `Đang gửi yêu cầu xóa…` while `removing.has(id)`; all delete buttons `aria-disabled` (no dialog on click) while `loadingMore`; the "Tải thêm" button `aria-disabled` while `!live.canLoadMore`; per-card `role="alert"`; `notice` above the list with `role="status"`. Keep the preview branch (`preview && DEV`) unchanged. Wire `LiveContractsScreen`.
- [ ] **Step 4: Run** the check in Chromium, then WebKit (named sessions, one engine at a time, close after). Then `npm run lint`, `npx tsc -b`, `npm test`, `npm run build`, and `final-audit.check.js` (preview path). Expected: all pass; unit counts = Task 0 baseline + new tests, `fail 0`.
- [ ] **Step 5: Commit** → `feat(contracts): delete a contract from history`. **Review gate.**

### Task 5: Runbook — monitoring failed physical deletion (docs only)

**Files:** Modify `docs/backend/MVP_RECOVERY_RUNBOOK.md:70-98`.

- [ ] **Step 1:** Under "Theo dõi chỉ đọc", add the three read-only queries from design §9 (selecting only `id`, `status`, `attempt_count`, timestamps, `last_error_code` from `public.data_deletion_requests`; no join to contracts, no paths, no filenames).
- [ ] **Step 2:** Under "Contract deletion và tombstone", add: the log signal `contract_deletion_retry_required` (`backend/app/workers/contracts.py:269`); "202 = accepted, `completed` = physically deleted"; every write (reset `attempt_count`, manual object removal) needs owner approval per case under AGENTS.md Database/MCP rules.
- [ ] **Step 3: Verify**: `git diff --check`; the queries are syntactically valid PostgreSQL (read them against `0005_contract_review_lifecycle.sql` column names: `status`, `attempt_count`, `lease_expires_at`, `created_at`, `last_error_code`).
- [ ] **Step 4: Commit** → `docs(runbook): monitor failed contract deletion`. **Review gate**, then whole-branch review.

### Task 6: Real-backend verification (owner-gated, no code)
**Prerequisite:** explicit owner approval for one deletion on the deployed backend with a **synthetic** contract on the test tenant account; no paid review is required (delete a contract whose review was never created, or one already completed).
- [ ] **Step 1:** Delete it from the History UI.
- [ ] **Step 2:** Record: DELETE 202; immediate `GET /api/v1/contracts/{id}` 404; after the worker runs, `GET /api/v1/deletion-requests/{id}` = `completed`; elapsed time.
- [ ] **Step 3:** Anything not observed (e.g. Storage object really gone) stays `UNVERIFIED` in the PR description.

## Acceptance (batch)
Design §11 items 1–9 pass with evidence from Tasks 0–5; item 10 recorded as observed or `UNVERIFIED`.

## Rollback
Revert the PR. Backend unchanged; deletions already accepted continue to completion on the worker. The runbook addition is harmless to keep.
