// Auth + account state machine. Framework-free so it can be tested in Node; `useAuth.ts` adapts it to React.
//
// Authority: the Supabase session says WHO is signed in (the SDK holds the token); the backend `GET /me` says what that
// user may do (`roles`). Local state is a cache of those answers, never proof of anything: it is dropped on sign-out and
// whenever a different user appears, and results of requests that belong to a previous user are discarded.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import { isApiError } from '../api/client.ts'
import { normalizePhone, type AccountApi, type BackendProfile, type ProfilePatch, type SelfAssignableRole } from '../api/accountApi.ts'
import type { ActionResult, AuthActions, SignUpInput } from './actions.ts'
import type { AuthEvent, AuthEventKind, AuthSnapshot, ProfileHints, SignOutResult } from './session.ts'

export type AccountState =
  | { status: 'loading' }
  | { status: 'ready'; profile: BackendProfile }
  | { status: 'error'; httpStatus: number; code: string; message: string }

/** Why the user is looking at a signed-out screen without having asked to sign out. */
export type AuthNotice = 'session_expired' | 'session_unreadable'

export interface AuthUser {
  id: string
  email: string | null
}

export interface AuthState {
  status: 'loading' | 'unconfigured' | 'signed_out' | 'signed_in'
  /** Public variables that are missing when `status` is `unconfigured`. */
  missingConfig: string[]
  user: AuthUser | null
  /** Backend profile and roles. Non-null only while signed in. */
  account: AccountState | null
  /** A password-recovery link was opened: the user must set a new password before anything else. */
  recovery: boolean
  notice: AuthNotice | null
}

export type OperationResult = { ok: true } | { ok: false; message: string; httpStatus: number }

export interface SessionApi {
  getAuthSnapshot(): Promise<AuthSnapshot>
  onAuthChange(listener: (event: AuthEvent) => void): () => void
  signOut(): Promise<SignOutResult>
}

export interface AuthControllerDeps {
  session: SessionApi
  actions: AuthActions
  account: AccountApi
  /** Waits before each automatic `GET /me` retry; its length is the retry budget. Default 1.5 s then 3 s. */
  retryDelaysMs?: readonly number[]
  /** Waits `ms`; must resolve (never reject) when `signal` aborts. Injectable for tests. */
  sleep?: (ms: number, signal: AbortSignal) => Promise<void>
}

// Hypothesis (not verified on a device): a cold Render instance takes 45-75 s to answer, and Safari may fail a request
// that gets no bytes for ~60 s with a generic network error. By the time the user taps "Thử lại" the instance is warm,
// so two short automatic retries absorb that first failure without a manual tap.
const DEFAULT_RETRY_DELAYS_MS = [1500, 3000] as const

function abortableSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve()
    const done = () => { clearTimeout(timer); signal.removeEventListener('abort', done); resolve() }
    const timer = setTimeout(done, ms)
    signal.addEventListener('abort', done, { once: true })
  })
}

const INITIAL: AuthState = { status: 'loading', missingConfig: [], user: null, account: null, recovery: false, notice: null }
const GENERIC_ERROR = 'Đã xảy ra lỗi. Vui lòng thử lại sau.'
const STALE: OperationResult = { ok: false, message: GENERIC_ERROR, httpStatus: 0 }

export function createAuthController(deps: AuthControllerDeps) {
  const retryDelaysMs = deps.retryDelaysMs ?? DEFAULT_RETRY_DELAYS_MS
  const sleep = deps.sleep ?? abortableSleep
  let state: AuthState = INITIAL
  let generation = 0
  let abort = new AbortController()
  let userInitiatedSignOut = false
  const hintsTried = new Set<string>()
  const listeners = new Set<() => void>()

  function set(next: Partial<AuthState>) {
    state = { ...state, ...next }
    for (const listener of [...listeners]) listener()
  }

  /** Invalidates every in-flight request and async result that belongs to the previous user/session. */
  function newGeneration() {
    generation += 1
    abort.abort()
    abort = new AbortController()
  }

  function failureOf(error: unknown): OperationResult & { ok: false } {
    return isApiError(error)
      ? { ok: false, message: error.message, httpStatus: error.status }
      : { ok: false, message: GENERIC_ERROR, httpStatus: 0 }
  }

  /** A 401 from the backend means the session is no longer valid: sign out locally and say so. */
  function expireSession() {
    newGeneration()
    set({ status: 'signed_out', user: null, account: null, recovery: false, notice: 'session_expired' })
    void deps.session.signOut()
  }

  /** Fills an EMPTY backend profile with the name/phone typed at registration (once per user and page load). */
  async function fillEmptyProfile(profile: BackendProfile, hints: ProfileHints, generationAtStart: number): Promise<BackendProfile> {
    if (hintsTried.has(profile.user_id)) return profile
    hintsTried.add(profile.user_id)
    const patch: ProfilePatch = {}
    if (profile.full_name === null && hints.fullName && hints.fullName.length <= 200) patch.full_name = hints.fullName
    const phone = hints.phone && profile.phone === null ? normalizePhone(hints.phone) : null
    if (phone) patch.phone = phone
    if (Object.keys(patch).length === 0) return profile
    try {
      const updated = await deps.account.patchMe(patch, abort.signal)
      return generationAtStart === generation ? updated : profile
    } catch {
      return profile // best effort: the user can still edit the profile later
    }
  }

  /** `GET /me` is retried automatically only for failures that a cold or restarting backend can cause. */
  function isTransient(error: unknown): boolean {
    if (!isApiError(error)) return false
    if (error.kind === 'network') return error.code !== 'REQUEST_TIMEOUT' // a timeout already cost the user the full wait
    return error.kind === 'http' && (error.status === 502 || error.status === 503 || error.status === 504)
  }

  async function loadAccount(hints: ProfileHints) {
    const mine = generation
    const signal = abort.signal
    for (let attempt = 0; ; attempt += 1) {
      try {
        const profile = await deps.account.getMe(signal)
        if (mine !== generation) return
        const filled = await fillEmptyProfile(profile, hints, mine)
        if (mine !== generation) return
        set({ account: { status: 'ready', profile: filled } })
        return
      } catch (error) {
        if (mine !== generation) return
        if (isApiError(error) && error.status === 401) {
          expireSession()
          return
        }
        if (attempt < retryDelaysMs.length && isTransient(error)) {
          await sleep(retryDelaysMs[attempt], signal) // resolves early when a newer generation aborts it
          if (mine !== generation) return
          continue
        }
        const failed = failureOf(error)
        set({ account: { status: 'error', httpStatus: failed.httpStatus, code: isApiError(error) ? error.code : 'UNKNOWN', message: failed.message } })
        return
      }
    }
  }

  let lastHints: ProfileHints = { fullName: null, phone: null }

  function applySnapshot(snapshot: AuthSnapshot, kind?: AuthEventKind) {
    if (snapshot.status === 'unconfigured') {
      newGeneration()
      set({ status: 'unconfigured', missingConfig: snapshot.missing, user: null, account: null, recovery: false })
      return
    }
    if (snapshot.status === 'signed_out') {
      const lost = state.status === 'signed_in' && !userInitiatedSignOut
      newGeneration()
      set({ status: 'signed_out', user: null, account: null, recovery: false, notice: lost ? 'session_expired' : state.notice })
      return
    }
    lastHints = snapshot.profileHints
    const user: AuthUser = { id: snapshot.userId, email: snapshot.email }
    if (state.user?.id !== user.id) {
      newGeneration() // a different user: nothing from the previous one may survive or arrive late
      set({ status: 'signed_in', user, account: { status: 'loading' }, recovery: kind === 'password_recovery', notice: null })
      void loadAccount(snapshot.profileHints)
    } else {
      set({ status: 'signed_in', user, recovery: kind === 'password_recovery' ? true : state.recovery })
    }
  }

  async function syncFromSession() {
    try {
      applySnapshot(await deps.session.getAuthSnapshot())
    } catch {
      newGeneration()
      set({ status: 'signed_out', user: null, account: null, recovery: false, notice: 'session_unreadable' })
    }
  }

  async function afterAction<T>(result: ActionResult<T>): Promise<ActionResult<T>> {
    if (result.ok) await syncFromSession() // do not depend on the order in which the SDK event arrives
    return result
  }

  return {
    getState: (): AuthState => state,
    subscribe(listener: () => void): () => void {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },

    /** Restores the SDK session and subscribes to auth events. Returns the cleanup function. */
    start(): () => void {
      let stopped = false
      const unsubscribe = deps.session.onAuthChange((event) => {
        if (!stopped) applySnapshot(event.snapshot, event.kind)
      })
      void syncFromSession()
      return () => {
        stopped = true
        unsubscribe()
        newGeneration()
      }
    },

    async signIn(email: string, password: string): Promise<ActionResult> {
      return afterAction(await deps.actions.signIn(email, password))
    },
    async signUp(input: SignUpInput): Promise<ActionResult<{ sessionCreated: boolean }>> {
      return afterAction(await deps.actions.signUp(input))
    },
    requestPasswordReset: (email: string): Promise<ActionResult> => deps.actions.requestPasswordReset(email),
    async updatePassword(password: string): Promise<ActionResult> {
      const result = await deps.actions.updatePassword(password)
      if (result.ok) set({ recovery: false })
      return result
    },

    /** Signs out this browser and drops every piece of user-specific state. Fails (and keeps the session) if the SDK fails. */
    async signOut(): Promise<OperationResult> {
      userInitiatedSignOut = true
      try {
        const result = await deps.session.signOut()
        if (result.status === 'failed') return { ok: false, message: 'Không thể đăng xuất. Vui lòng thử lại.', httpStatus: 0 }
        newGeneration()
        set({ status: result.status === 'unconfigured' ? 'unconfigured' : 'signed_out', user: null, account: null, recovery: false, notice: null })
        return { ok: true }
      } finally {
        userInitiatedSignOut = false
      }
    },

    async refreshAccount(): Promise<void> {
      if (state.status !== 'signed_in') return
      newGeneration()
      set({ account: { status: 'loading' } })
      await loadAccount(lastHints)
    },

    /** `POST /me/roles`. Roles are only ever added by the backend; the response replaces the cached profile. */
    async activateRole(role: SelfAssignableRole): Promise<OperationResult> {
      const mine = generation
      try {
        const profile = await deps.account.activateRole(role, abort.signal)
        if (mine !== generation) return STALE
        set({ account: { status: 'ready', profile } })
        return { ok: true }
      } catch (error) {
        if (mine !== generation) return STALE
        if (isApiError(error) && error.status === 401) expireSession()
        return failureOf(error)
      }
    },

    /** `PATCH /me` with the supported fields only. */
    async updateProfile(patch: ProfilePatch): Promise<OperationResult> {
      const mine = generation
      try {
        const profile = await deps.account.patchMe(patch, abort.signal)
        if (mine !== generation) return STALE
        set({ account: { status: 'ready', profile } })
        return { ok: true }
      } catch (error) {
        if (mine !== generation) return STALE
        if (isApiError(error) && error.status === 401) expireSession()
        return failureOf(error)
      }
    },

    dismissNotice(): void {
      if (state.notice !== null) set({ notice: null })
    },
  }
}

export type AuthController = ReturnType<typeof createAuthController>
