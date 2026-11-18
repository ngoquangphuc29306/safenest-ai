# GAP-03 Listing Visibility Toggle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A landlord can show or hide their listing from the listing editor, using the existing `POST /landlord/listings/{id}/show|hide`.

**Architecture:** Frontend-only. Two API methods in `landlordApi.ts`, one pure label/action helper in `listingStatus.ts`, one `setVisibility` operation in `useListingEditor`, one control in `CreateListingScreen`. Backend unchanged.

**Tech Stack:** React + TypeScript; `node --test --experimental-strip-types`; mocked `playwright-cli` checks.

**Spec:** `docs/superpowers/specs/2026-11-18-listing-visibility-moderation-design.md` (Part A)

## Global Constraints
- Batch **B2**. Branch `feat/listing-visibility-toggle` from `dev` (after B0 merged), own worktree + `npm ci`. Draft PR only on owner request. No new dependency, no backend change.
- Moderation status, landlord visibility and admin block stay separate (D-01; `listingStatus.ts:1`). Never infer "public" from `approved`; use `isPubliclyVisible`.
- State after a call = the `ManagedListing` the server returned; never toggle locally.
- Copy = design Part A table **A1.1**, verbatim (pending owner approval); buttons `Hiển thị tin` / `Ẩn tin`.
- `visibilityLabel` output and the list screen labels stay unchanged.

## Execution & Review Protocol (subagent-driven)
Implementer per task; fresh reviewer after each task, checking especially that no label is derived from moderation status alone. Whole-branch review at the end.

## Review Focus
1. `admin_blocked === true` with `landlord_visibility === 'visible'`: no button action, blocked copy, zero requests. → Task 2 test + Task 3 check.
2. Archived listing (backend 404 on show/hide): editor shows `Không tìm thấy tin đăng này.`-class error from `describeLandlordError`, state unchanged. → Task 3 check.
3. Double tap while the request is pending: one request. → Task 3 check.
4. Leaving the editor while the request is pending: no state update after unmount (the editor's `abort` controller). → Task 2 hook uses `abort.current.signal`.
5. Preview mode (`preview === true`): no network call; control hidden (preview has no real listing). → Task 3 step 3.

---

### Task 0: Baseline (no code)
- [ ] Worktree; `npm ci`; `npm test`, `npm run lint`, `npm run build`. Gate: `fail 0`, 2 skipped, lint 0 errors, build exit 0. Record counts.

### Task 1: `showListing` / `hideListing` client methods

**Files:**
- Modify: `frontend/src/lib/api/landlordApi.ts:198-238`
- Test: `frontend/tests/lib/landlord-api.test.ts`

**Interfaces:**
- Produces: `showListing(listingId: string, signal?: AbortSignal): Promise<ManagedListing>`, `hideListing(listingId: string, signal?: AbortSignal): Promise<ManagedListing>` (POST, no body, parsed by `parseManagedListing`).

- [ ] **Step 1: Write failing test** `show/hide POST the documented paths with the token and return the parsed listing`: mock returns a managed listing with `landlord_visibility: 'visible'`; assert method `POST`, URL `/api/v1/landlord/listings/${L1}/show` then `/hide`, bearer header, no request body, parsed `landlord_visibility`. Extend the existing `ids that are not UUIDs never reach the URL` test to the two new methods.
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/landlord-api.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** both methods with `checked(listingId)` and `client.post(`${base}/${listingId}/show|hide`, { token, signal })`.
- [ ] **Step 4: Run** the file. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(landlord): show/hide listing client`.

### Task 2: Visibility control model + hook operation

**Files:**
- Modify: `frontend/src/features/landlord/listingStatus.ts`
- Modify: `frontend/src/features/landlord/useListingEditor.ts:343-…` (returned object)
- Test: `frontend/tests/lib/landlord-lifecycle.test.ts` (or new `frontend/tests/lib/listing-visibility.test.ts` if the former is about another module)

**Interfaces:**
- Consumes: Task 1 methods.
- Produces:
  - `type VisibilityInput = VisibilityFields & { latest_version_status: VersionStatus | null }`
  - `visibilityControl(listing: VisibilityInput): { action: 'show' | 'hide' | null; buttonLabel: string | null; statusLabel: string; hint: string }` — implements design table A1.1 rows 1–7 exactly (`statusLabel` = `visibilityLabel(listing)`; `withdrawn` treated as `draft`).
  - Hook: `setVisibility(visible: boolean): Promise<void>` and `visibilityBusy: boolean`; the editor builds `VisibilityInput` from the loaded `ManagedListing` (`latest_version_status` = status of `latestVersion(listing)`).

- [ ] **Step 1: Write failing tests** for `visibilityControl`: one test per row 1–7 of table A1.1 (plus `withdrawn` → same as `draft`, and `admin_blocked` with `visible` + public → row 1), asserting `action`, `buttonLabel`, `statusLabel`, `hint` verbatim. Add a guard test: no row with `current_public_version_id === null` returns `statusLabel === 'Đang hiển thị công khai'`.
- [ ] **Step 2: Run** the test file. Expected: FAIL.
- [ ] **Step 3: Implement** `visibilityControl`; in the hook, `setVisibility` returns early when `visibilityBusy` or no listing; calls `show/hideListing(listing.id, abort.current.signal)`; on success `setListing(result)` (and keep `generation` stale-checks like other operations at `useListingEditor.ts:206`); on error `setNotice({ tone: 'error', text: describeLandlordError(error) })`.
- [ ] **Step 4: Run** the test file and `npx tsc -b`. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(landlord): visibility control model`.

### Task 3: Control in the editor + browser check

**Files:**
- Modify: `frontend/src/features/landlord/CreateListingScreen.tsx:76-82`
- Modify: `frontend/tests/browser/landlord-live.check.js` (add cases; reuse its fake backend)

- [ ] **Step 1: Add browser cases** to `landlord-live.check.js`: fake `POST …/show|hide` returning the updated listing and counting calls. Cases: `show-then-hide` (labels flip, 1 request each, list screen shows `Đang hiển thị công khai` only when the fake listing has a public version); `approved-but-hidden` (row 4 hint visible, `Hiển thị tin` → row 5); `public-with-pending-edit` (row 6 hint); `blocked` (no button action, blocked text, 0 requests); `archived-404` (error notice, label unchanged); `double-tap` (response delayed 800 ms, 1 request); width 375 no horizontal overflow; keyboard Tab+Enter works.
- [ ] **Step 2: Run** (dev server per the check header, named session `gap03`, Chromium). Expected: FAIL.
- [ ] **Step 3: Implement**: render under the status line (`:79`) a `<p>` with the hint and a `sn-button sn-button--secondary` button with `control.buttonLabel`, `aria-disabled` while `visibilityBusy`; omit the button when `preview` or `control.action === null` (show `control.statusLabel` + `control.hint` only). Field names are exactly Task 2's return type (`action`, `buttonLabel`, `statusLabel`, `hint`); there is no `label` field.
- [ ] **Step 4: Run** the check in Chromium and WebKit; then `npm run lint`, `npx tsc -b`, full unit suite, `npm run build`, and existing `landlord-mobile.check.js`, `landlord-consent.check.js`. Expected: all pass.
- [ ] **Step 5: Commit** → `feat(landlord): show or hide a listing from the editor`.

### Task 4: Real-backend verification (gated)
**Prerequisite:** owner approval; test landlord account; an admin to approve (GAP-04 UI or the documented curl).
- [ ] Toggle `Hiển thị tin` on a synthetic listing, approve it, confirm it appears in `GET /api/v1/rooms`; `Ẩn tin` → `GET /api/v1/rooms/{id}` 404. Record observed results; otherwise `UNVERIFIED`.

## Rollback
Revert the PR. Visibility values already set stay in the DB and remain valid (same values the API always allowed).
