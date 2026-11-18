# GAP-02 Privacy Notice Release Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Vercel Production build fails closed when the data-processing notice is not approved — including when the Vercel environment is missing or unknown — while local, CI and Vercel Preview builds keep working; approved content lands before the gate is merged.

**Architecture:** Pure functions next to `dataNotice.ts` decide (1) whether the gate is on from environment variables and (2) why a notice is not releasable. A tiny Vite plugin in `vite.config.ts` logs the decision and fails the build. No runtime bundle change.

**Tech Stack:** Vite 8 config (TypeScript), `node --test --experimental-strip-types`.

**Spec:** `docs/superpowers/specs/2026-11-18-privacy-notice-gate-design.md`

## Global Constraints
- G-PRIV stays **BLOCKED**. Never set `status: 'approved'` or a `policyUrl` without owner-supplied, approved text and URL (`dataNotice.ts:1-2,6`).
- Gate rules exactly as design §7 table (order matters). Only the exact string `'true'` forces the gate; any non-empty `VERCEL` means "on Vercel" (security review B4); only exact `'preview'` / `'development'` turn it off on Vercel.
- No bypass/override variable (design §8 A4).
- Log line format: `notice-gate: <on|off> (<reason>)[ pass|fail]`, reasons `forced`, `vercel preview`, `vercel development`, `vercel production`, `vercel env missing`, `vercel env unknown`, `not vercel`. Never print notice paragraphs.
- Failure message: `Data-processing notice is not releasable: status=<status>, policyUrl=<missing|invalid|ok>[, paragraphs=empty]` (`ok` = a valid public HTTPS URL on a notice that is still not releasable for another reason; implementation decision 2026-11-18).
- No new dependency. Out of scope: Gemini data handling, tier, billing.
- **Merge order (design §10): B4 must not be merged before B4'.** B4 may be implemented and reviewed as a Draft.
- Batch **B4** = Tasks 0–3 (branch `feat/privacy-notice-gate`); batch **B4'** = Task 4 (branch `feat/privacy-notice-approved`); Task 5 = owner rollout.

## Execution & Review Protocol (subagent-driven)
- Implementer per task, fresh reviewer after each task.
- **Independent security review** (separate subagent, e.g. `agent-skills:security-auditor`) on the finished B4 branch, focused on: every way the gate can evaluate to `off` on a production deployment; env var spoofing in preview; whether any notice content leaks into logs.

## Review Focus
1. `VERCEL=1` with `VERCEL_ENV` unset, empty, `Production` (capital P) or `staging` → gate ON. → Task 1 table tests.
2. `SAFENEST_REQUIRE_APPROVED_NOTICE` = `'TRUE'`, `'1'`, `' true'` → not forced (falls through to the other rules). → Task 1.
3. `npm run dev` never runs the gate (`apply: 'build'`). → Task 2 step 4.
4. CI (B0) builds with neither `VERCEL` nor the flag → `off (not vercel)`, green. → Task 2 step 3.
5. `RELEASE_GATE=1` test stays red while the notice is `demo`. → Task 2 step 4.

---

### Task 0: Baseline (no code)
- [ ] Worktree on `feat/privacy-notice-gate` from `dev` (after B0 merged); `npm ci`; `npm test`, `npm run lint`, `npm run build`. Gate: `fail 0`, 2 skipped, lint 0 errors, build exit 0. Record counts.

### Task 1: Gate decision functions

**Files:**
- Create: `frontend/src/features/contract-review/pages/releaseGate.ts`
- Test: `frontend/tests/lib/release-gate.test.ts`

**Interfaces:**
- Consumes: `DataNotice`, `isNoticeReleasable` (`dataNotice.ts`).
- Produces:
  - `type GateEnv = Readonly<Record<string, string | undefined>>`
  - `noticeGateMode(env: GateEnv): { on: boolean; reason: 'forced' | 'vercel preview' | 'vercel development' | 'vercel production' | 'vercel env missing' | 'vercel env unknown' | 'not vercel' }`
  - `noticeGateFailure(notice: DataNotice): string | null` — `null` when releasable, else the Global Constraints failure message.

- [ ] **Step 1: Write failing tests** as one table for `noticeGateMode`: `{}` → off/not vercel; `{SAFENEST_REQUIRE_APPROVED_NOTICE:'true'}` → on/forced; `{SAFENEST_REQUIRE_APPROVED_NOTICE:'TRUE'}`, `'1'`, `' true'` → off/not vercel; `{VERCEL:'1', VERCEL_ENV:'preview'}` → off; `'development'` → off; `'production'` → on/vercel production; no `VERCEL_ENV` → on/vercel env missing; `''` → on/vercel env missing; `'Production'`, `'staging'` → on/vercel env unknown; `{VERCEL:'1', VERCEL_ENV:'preview', SAFENEST_REQUIRE_APPROVED_NOTICE:'true'}` → on/forced. For `noticeGateFailure`: `DATA_NOTICE` → contains `status=demo` and `policyUrl=missing`; approved + `http://x.vn` → `policyUrl=invalid`; approved + valid URL + `[]` paragraphs → `paragraphs=empty`; approved + `https://policy.safenest.test/p` → `null`; no result contains any `DATA_NOTICE.paragraphs` text.
- [ ] **Step 2: Run** `node --test --experimental-strip-types tests/lib/release-gate.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** both functions (`.ts` import extensions like the rest of `pages/`).
- [ ] **Step 4: Run** it. Expected: PASS.
- [ ] **Step 5: Commit** → `feat(privacy): fail-closed release gate decision`. **Review gate.**

### Task 2: Vite build plugin

**Files:**
- Modify: `frontend/vite.config.ts`
- Modify: `frontend/.env.example` (comment block: gate rules, no secret, no override)
- Modify: `docs/backend/CLOUD_5_4_STAGING_DEPLOY_GUIDE.md` (Vercel section: the gate, its log line, merge-order rule, and "another host must set `SAFENEST_REQUIRE_APPROVED_NOTICE=true` for production")

**Interfaces:** Consumes Task 1.

- [ ] **Step 1:** Add plugin `safenest-notice-gate`, `apply: 'build'`, `buildStart`: `const mode = noticeGateMode(process.env)`; `const failure = mode.on ? noticeGateFailure(DATA_NOTICE) : null`; print the R7 line; `if (failure) this.error(failure)`. Comment: why the missing-env case is ON.
- [ ] **Step 2: Verify forced**: PowerShell `$env:SAFENEST_REQUIRE_APPROVED_NOTICE='true'; npm run build; Remove-Item Env:SAFENEST_REQUIRE_APPROVED_NOTICE` → non-zero exit; output has `notice-gate: on (forced) fail` and the failure message.
- [ ] **Step 3: Verify defaults**: `npm run build` (no vars) → exit 0, `notice-gate: off (not vercel)`. Simulated Vercel: `$env:VERCEL='1'; npm run build` (no `VERCEL_ENV`) → fails with `on (vercel env missing) fail`; `$env:VERCEL_ENV='preview'; npm run build` → exit 0, `off (vercel preview)`; remove both vars afterwards.
- [ ] **Step 4: Regression**: with the flag set, `npx vite --port 5199 --strictPort` starts (stop it); `npm run lint`; `npx tsc -b`; `npm test`; `$env:RELEASE_GATE='1'; node --test --experimental-strip-types tests/lib/data-notice.test.ts; Remove-Item Env:RELEASE_GATE` → still FAILS (expected while `demo`).
- [ ] **Step 5: Commit** → `feat(privacy): notice gate for Vercel production builds`. **Review gate**, then the independent security review.

### Task 3: Preview evidence on Vercel (owner-authorized push)
- [ ] **Step 1:** Ask the owner to authorize pushing `feat/privacy-notice-gate` (Draft PR, **not to be merged** — design §10).
- [ ] **Step 2:** From the Vercel Preview deployment build log, record the line `notice-gate: off (vercel preview)`. If it shows `off (not vercel)` (system variables not exposed) or `on (vercel env missing|unknown)`, the design assumption is wrong: stop and report; the owner must then also set `SAFENEST_REQUIRE_APPROVED_NOTICE=true` on Vercel Production before B4 can count as fail-closed (design §7 risk a).
- [ ] **Step 3:** Record result in the PR; until observed, the assumption stays `UNVERIFIED`.

### Task 4 (B4'): Approved content swap — BLOCKED on owner Q1, Q2

**Prerequisites:** owner supplies approved paragraphs, acknowledgement label and the public HTTPS policy URL; B1 is on production if paragraph 3 mentions deletion.

**Files:** `frontend/src/features/contract-review/pages/dataNotice.ts`, `frontend/tests/lib/data-notice.test.ts`, `frontend/tests/browser/multi-page-input.check.js:450` (expected label), `frontend/tests/browser/contract-review-flow.check.js` (if it asserts text).

- [ ] **Step 1:** Update tests: assert `status === 'approved'` (replace `data-notice.test.ts:13-14`), paragraphs/label verbatim (`:25-32`).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Set `status`, paragraphs, label, `policyUrl` exactly as supplied; update the header comment.
- [ ] **Step 4:** `npm test`; `RELEASE_GATE=1` test → PASS; `contract-review-flow.check.js`, `multi-page-input.check.js` (Chromium + WebKit) → pass.
- [ ] **Step 5:** Commit → `feat(privacy): approved data-processing notice`. **Review gate** (reviewer compares strings to the owner-supplied source verbatim).

### Task 5: Rollout (owner)
- [ ] Merge B4' first (or B4'+B4 together), then B4 (design §10).
- [ ] Owner triggers a Production deployment and shares the log line `notice-gate: on (vercel production) pass`. Only then may G-PRIV be marked PASSED (design §11 item 8).

## Rollback
Revert the B4 PR (the gate disappears; production builds as today). B4' content can stay (it is the approved text). If a production build is blocked unexpectedly, reverting B4 is the only supported unblock — there is no override variable by design.
