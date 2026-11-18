# GAP-06 Frontend CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every PR and push to `dev` or `main` runs frontend lint, unit tests and the production build (which includes `tsc -b`) on Node 22, starting from a recorded, valid baseline.

**Architecture:** One `test` script in `frontend/package.json`; rewrite `.github/workflows/frontend-ci.yml` triggers, Node version, permissions, concurrency and steps. No application code changes.

**Tech Stack:** GitHub Actions (`actions/checkout@v4`, `actions/setup-node@v4`), npm, Node 22.

**Spec:** `docs/superpowers/specs/2026-11-18-frontend-ci-design.md`

## Global Constraints
- Batch **B0**. Branch `ci/frontend-dev-gate` from `dev`, own worktree. Push/Draft PR only when the owner authorizes (needed for Task 3).
- No new dependency; lockfile unchanged (`npm ci` only); no secret; `permissions: contents: read`; trigger `pull_request` (never `pull_request_target`); no `paths` filter.
- Node `22`; job name exactly `Frontend lint, typecheck, test, build`.
- Do not set `SAFENEST_REQUIRE_APPROVED_NOTICE` or `VERCEL_ENV` in CI (GAP-02).
- No `continue-on-error`, `|| true`, skipped tests or relaxed lint rules to make CI green.

## Execution & Review Protocol (subagent-driven)
- Implementer subagent per task; fresh reviewer after each task (checks YAML against the Global Constraints line by line and that no secret/permission widening appears).
- Task 3 needs the owner to authorize a push; the agent stops and asks before pushing.

## Review Focus
1. A PR that touches only `docs/` must still produce a green check. → Task 3 step 3.
2. The test glob must be quoted so Linux shells pass it to Node unexpanded. → Task 1 script.
3. A failing unit test or lint error must fail the job. → Task 3 steps 4–5.
4. Concurrency must not cancel `push` runs on `dev` because of a PR (group by `github.ref`). → Task 2.
5. Windows developers still run `npm test` locally. → Task 1 step 2 run in PowerShell.

---

### Task 0: Valid baseline (no code)
- [ ] **Step 1:** New worktree on `ci/frontend-dev-gate` from `dev`; `cd frontend`; `node --version` (record); `npm ci` (record exit code; on failure stop and report — do not run `npm install`).
- [ ] **Step 2:** `npm run lint`; `node --test --experimental-strip-types "tests/**/*.test.ts"`; `npm run build`. Record lint errors/warnings, `tests/pass/fail/skipped`, build exit code and initial chunk size.
- [ ] **Step 3: Gate**: `fail 0`, exactly 2 skipped (`RELEASE_GATE`, sample PDF export), lint 0 errors, build exit 0. Otherwise stop B0 and report the failures to the owner. Write the recorded numbers into the PR description draft.

### Task 1: `npm test` script

**Files:** Modify `frontend/package.json:6-10`.

- [ ] **Step 1:** Add `"test": "node --test --experimental-strip-types \"tests/**/*.test.ts\""`.
- [ ] **Step 2: Run** `npm test` in PowerShell from `frontend/`. Expected: identical counts to Task 0.
- [ ] **Step 3: Commit** → `chore(frontend): npm test runs the unit suite`. **Review gate.**

### Task 2: Workflow

**Files:** Modify `.github/workflows/frontend-ci.yml` (whole file).

- [ ] **Step 1:** `on: { pull_request: { branches: [dev, main] }, push: { branches: [dev, main] } }`; top-level `permissions: { contents: read }`; `concurrency: { group: frontend-ci-${{ github.ref }}, cancel-in-progress: true }`.
- [ ] **Step 2:** Job `frontend`, `name: Frontend lint, typecheck, test, build`, `runs-on: ubuntu-latest`, `timeout-minutes: 15`, `defaults.run.working-directory: frontend`; steps: checkout → setup-node `22` with `cache: npm`, `cache-dependency-path: frontend/package-lock.json` → `node --version` → `npm ci` → `npm run lint` → `npm test` → `npm run build` with `env: { VITE_ENABLE_FRONTEND_PREVIEW: 'false' }`.
- [ ] **Step 3: Static check**: `Select-String -Path .github/workflows/frontend-ci.yml -Pattern 'secrets\.|pull_request_target|continue-on-error|paths:'` → no match.
- [ ] **Step 4: Commit** → `ci(frontend): lint, test and build on dev and main`. **Review gate.**

### Task 3: Verify on GitHub (owner-authorized push)
- [ ] **Step 1:** Ask the owner to authorize pushing `ci/frontend-dev-gate` and opening a **Draft** PR into `dev`. Do not proceed without it.
- [ ] **Step 2:** Run green; check name exact; log shows Node 22.x; `npm test` counts equal Task 0 (design §6 items 1–2).
- [ ] **Step 3:** Push a commit that changes only a file under `docs/` (tick the checklist boxes of this plan) → run triggered and green (item 3).
- [ ] **Step 4:** Push a commit breaking one assertion → red at `npm test`; revert it (item 4).
- [ ] **Step 5:** Push a commit with a lint error → red at `npm run lint`; revert it (item 5).
- [ ] **Step 6:** Record run URLs, durations and the final green run in the PR description (items 6–7). **Review gate** (whole branch).

### Task 4: Branch protection (owner action)
- [ ] After merge, the owner adds required checks on `dev`: `Frontend lint, typecheck, test, build`, `Backend Lint & Test`, and provides evidence (design §6 items 8–9). Until then the roadmap records the gate as `UNVERIFIED`.

## Rollback
Revert the PR; remove the required check in GitHub settings if it was added. No runtime impact.
