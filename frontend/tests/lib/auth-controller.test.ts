// MOCK_VERIFIED: session, Supabase actions and the backend are fakes. This verifies the state machine, not a real login.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import type { AccountApi, BackendProfile } from '../../src/lib/api/accountApi.ts'
import type { ActionResult, AuthActions } from '../../src/lib/auth/actions.ts'
import { createAuthController, type AuthController } from '../../src/lib/auth/authController.ts'
import { AuthSessionError, type AuthEvent, type AuthEventKind, type AuthSnapshot, type SignOutResult } from '../../src/lib/auth/session.ts'

const flush = () => new Promise((resolve) => setTimeout(resolve, 0))
const profile = (id: string, roles: BackendProfile['roles'], extra: Partial<BackendProfile> = {}): BackendProfile =>
  ({ user_id: id, full_name: 'Tên', phone: '0901234567', phone_sharing_consent_at: null, roles, ...extra })
const signedIn = (id: string, email = `${id}@example.test`, hints = { fullName: null as string | null, phone: null as string | null }): AuthSnapshot =>
  ({ status: 'signed_in', userId: id, email, profileHints: hints, expiresAt: 1_900_000_000 })
const SIGNED_OUT: AuthSnapshot = { status: 'signed_out' }
const apiError = (status: number, code: string) => new ApiError({ kind: 'http', status, code })
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b })
  return { promise, resolve, reject }
}

function harness(initial: AuthSnapshot = SIGNED_OUT, retry: { retryDelaysMs?: number[]; sleep?: (ms: number, signal: AbortSignal) => Promise<void> } = {}) {
  let current = initial
  const listeners = new Set<(event: AuthEvent) => void>()
  const log = { signOut: 0, getMe: 0, patch: [] as unknown[], activate: [] as unknown[], signals: [] as AbortSignal[], signIn: [] as unknown[] }
  const behaviour = {
    snapshotError: false,
    signOutResult: { status: 'signed_out' } as SignOutResult,
    getMe: async (): Promise<BackendProfile> => profile('u1', ['tenant']),
    patchMe: async (patch: unknown): Promise<BackendProfile> => profile('u1', ['tenant'], patch as Partial<BackendProfile>),
    activateRole: async (role: string): Promise<BackendProfile> => profile('u1', [role as 'tenant']),
    signIn: async (): Promise<ActionResult> => ({ ok: true, value: null }),
    signUp: async (): Promise<ActionResult<{ sessionCreated: boolean }>> => ({ ok: true, value: { sessionCreated: false } }),
    updatePassword: async (): Promise<ActionResult> => ({ ok: true, value: null }),
  }
  const emit = (kind: AuthEventKind, snapshot: AuthSnapshot) => { current = snapshot; for (const listener of [...listeners]) listener({ kind, snapshot }) }
  const controller: AuthController = createAuthController({
    ...retry,
    session: {
      async getAuthSnapshot() { if (behaviour.snapshotError) throw new AuthSessionError(); return current },
      onAuthChange(listener) { listeners.add(listener); return () => { listeners.delete(listener) } },
      async signOut() { log.signOut += 1; return behaviour.signOutResult },
    },
    actions: {
      signIn: async (...args) => { log.signIn.push(args); return behaviour.signIn() },
      signUp: async () => behaviour.signUp(),
      requestPasswordReset: async () => ({ ok: true, value: null }),
      updatePassword: async () => behaviour.updatePassword(),
    } satisfies AuthActions,
    account: {
      getMe: async (signal) => { log.getMe += 1; if (signal) log.signals.push(signal); return behaviour.getMe(signal) },
      patchMe: async (patch) => { log.patch.push(patch); return behaviour.patchMe(patch) },
      activateRole: async (role) => { log.activate.push(role); return behaviour.activateRole(role) },
    } satisfies AccountApi,
  })
  return { controller, behaviour, log, emit, setSession: (snapshot: AuthSnapshot) => { current = snapshot } }
}

test('startup: loading, then signed_out when there is no session', async () => {
  const { controller } = harness()
  assert.equal(controller.getState().status, 'loading')
  const stop = controller.start()
  await flush()
  assert.deepEqual(controller.getState(), { status: 'signed_out', missingConfig: [], user: null, account: null, recovery: false, notice: null })
  stop()
})

test('missing Supabase configuration is its own state (not signed_out)', async () => {
  const { controller } = harness({ status: 'unconfigured', missing: ['VITE_SUPABASE_URL'] })
  controller.start()
  await flush()
  assert.equal(controller.getState().status, 'unconfigured')
  assert.deepEqual(controller.getState().missingConfig, ['VITE_SUPABASE_URL'])
})

test('session restoration after a refresh: signed_in, account loads from the backend, roles are the backend roles', async () => {
  const { controller, behaviour, log } = harness(signedIn('u1'))
  behaviour.getMe = async () => profile('u1', ['tenant', 'landlord'])
  controller.start()
  await flush()
  const state = controller.getState()
  assert.equal(state.status, 'signed_in')
  assert.deepEqual(state.user, { id: 'u1', email: 'u1@example.test' })
  assert.deepEqual(state.account, { status: 'ready', profile: profile('u1', ['tenant', 'landlord']) })
  assert.equal(log.getMe, 1)
})

test('an unreadable stored session becomes signed_out with a notice, not a crash', async () => {
  const { controller, behaviour } = harness(signedIn('u1'))
  behaviour.snapshotError = true
  controller.start()
  await flush()
  assert.equal(controller.getState().status, 'signed_out')
  assert.equal(controller.getState().notice, 'session_unreadable')
})

test('successful login: signed_in and the account loads (no fake success)', async () => {
  const h = harness()
  h.controller.start()
  await flush()
  h.behaviour.signIn = async () => { h.setSession(signedIn('u1')); return { ok: true, value: null } }
  const result = await h.controller.signIn('a@b.vn', 'pw')
  await flush()
  assert.equal(result.ok, true)
  assert.equal(h.controller.getState().status, 'signed_in')
  assert.equal(h.controller.getState().account?.status, 'ready')
})

test('incorrect credentials: still signed_out and no account request is made', async () => {
  const h = harness()
  h.controller.start()
  await flush()
  h.behaviour.signIn = async () => ({ ok: false, code: 'invalid_credentials', message: 'Email hoặc mật khẩu không đúng.' })
  const result = await h.controller.signIn('a@b.vn', 'wrong')
  assert.deepEqual(result, { ok: false, code: 'invalid_credentials', message: 'Email hoặc mật khẩu không đúng.' })
  assert.equal(h.controller.getState().status, 'signed_out')
  assert.equal(h.log.getMe, 0)
})

test('registration: a session means signed in; "confirm your email" leaves the user signed out', async () => {
  const withSession = harness()
  withSession.controller.start()
  await flush()
  withSession.behaviour.signUp = async () => { withSession.setSession(signedIn('u1')); return { ok: true, value: { sessionCreated: true } } }
  assert.deepEqual(await withSession.controller.signUp({ email: 'a@b.vn', password: 'x', fullName: 'A', phone: '' }), { ok: true, value: { sessionCreated: true } })
  await flush()
  assert.equal(withSession.controller.getState().status, 'signed_in')

  const confirmation = harness()
  confirmation.controller.start()
  await flush()
  const result = await confirmation.controller.signUp({ email: 'a@b.vn', password: 'x', fullName: 'A', phone: '' })
  assert.deepEqual(result, { ok: true, value: { sessionCreated: false } })
  assert.equal(confirmation.controller.getState().status, 'signed_out')
  assert.equal(confirmation.log.getMe, 0)
})

test('password recovery: the recovery link signs the user in and requires a new password before anything else', async () => {
  const h = harness()
  h.controller.start()
  await flush()
  h.emit('signed_in', signedIn('u1'))
  h.emit('password_recovery', signedIn('u1'))
  await flush()
  assert.equal(h.controller.getState().recovery, true)
  assert.equal(h.log.getMe, 1, 'the account is not reloaded for the same user')
  h.behaviour.updatePassword = async () => ({ ok: false, code: 'weak_password', message: 'weak' })
  assert.equal((await h.controller.updatePassword('x')).ok, false)
  assert.equal(h.controller.getState().recovery, true, 'recovery stays pending when the update fails')
  h.behaviour.updatePassword = async () => ({ ok: true, value: null })
  assert.equal((await h.controller.updatePassword('Strong-Pass-1')).ok, true)
  assert.equal(h.controller.getState().recovery, false)
})

test('token refresh for the same user changes nothing and triggers no reload', async () => {
  const h = harness(signedIn('u1'))
  h.controller.start()
  await flush()
  const before = h.controller.getState().account
  h.emit('token_refreshed', signedIn('u1'))
  await flush()
  assert.equal(h.controller.getState().account, before)
  assert.equal(h.log.getMe, 1)
})

test('an expired session (SDK signs out by itself) clears everything and says why', async () => {
  const h = harness(signedIn('u1'))
  h.controller.start()
  await flush()
  h.emit('signed_out', SIGNED_OUT)
  assert.deepEqual(h.controller.getState(), { status: 'signed_out', missingConfig: [], user: null, account: null, recovery: false, notice: 'session_expired' })
  h.controller.dismissNotice()
  assert.equal(h.controller.getState().notice, null)
})

test('backend 401 on /me means an invalid session: signed out locally with a notice', async () => {
  const h = harness(signedIn('u1'))
  h.behaviour.getMe = async () => { throw apiError(401, 'AUTHENTICATION_REQUIRED') }
  h.controller.start()
  await flush()
  assert.equal(h.controller.getState().status, 'signed_out')
  assert.equal(h.controller.getState().notice, 'session_expired')
  assert.equal(h.log.signOut, 1)
})

for (const [status, code] of [[403, 'FORBIDDEN'], [422, 'VALIDATION_ERROR'], [503, 'DEPENDENCY_UNAVAILABLE']] as const) {
  test(`backend ${status} on /me keeps the session and exposes a safe account error (retry is possible)`, async () => {
    const h = harness(signedIn('u1'), { sleep: async () => {} }) // 502/503/504 are retried automatically; skip the real waits
    h.behaviour.getMe = async () => { throw apiError(status, code) }
    h.controller.start()
    await flush()
    const state = h.controller.getState()
    assert.equal(state.status, 'signed_in')
    assert.equal(state.account?.status, 'error')
    if (state.account?.status === 'error') {
      assert.equal(state.account.httpStatus, status)
      assert.equal(state.account.code, code)
    }
    h.behaviour.getMe = async () => profile('u1', ['tenant'])
    await h.controller.refreshAccount()
    assert.equal(h.controller.getState().account?.status, 'ready')
  })
}

test('logout clears all user state and ignores a response that arrives afterwards', async () => {
  const h = harness(signedIn('u1'))
  const slow = deferred<BackendProfile>()
  h.behaviour.getMe = () => slow.promise
  h.controller.start()
  await flush()
  assert.equal(h.controller.getState().account?.status, 'loading')
  assert.deepEqual(await h.controller.signOut(), { ok: true })
  assert.deepEqual(h.controller.getState(), { status: 'signed_out', missingConfig: [], user: null, account: null, recovery: false, notice: null })
  assert.equal(h.log.signals[0].aborted, true, 'the in-flight request is aborted')
  slow.resolve(profile('u1', ['landlord']))
  await flush()
  assert.equal(h.controller.getState().account, null, 'the late answer must not repopulate the cleared state')
})

test('a failed sign-out keeps the session (and says so) instead of pretending', async () => {
  const h = harness(signedIn('u1'))
  h.controller.start()
  await flush()
  h.behaviour.signOutResult = { status: 'failed' }
  const result = await h.controller.signOut()
  assert.equal(result.ok, false)
  assert.equal(h.controller.getState().status, 'signed_in')
  assert.equal(h.controller.getState().notice, null)
})

test('user switching: the previous user\'s late answer never reaches the new user', async () => {
  const h = harness(signedIn('userA'))
  const slowA = deferred<BackendProfile>()
  h.behaviour.getMe = () => slowA.promise
  h.controller.start()
  await flush()
  h.behaviour.getMe = async () => profile('userB', ['landlord'])
  h.emit('signed_in', signedIn('userB'))
  await flush()
  assert.equal(h.controller.getState().user?.id, 'userB')
  assert.deepEqual(h.controller.getState().account, { status: 'ready', profile: profile('userB', ['landlord']) })
  slowA.resolve(profile('userA', ['tenant']))
  await flush()
  assert.equal(h.controller.getState().account?.status === 'ready' && h.controller.getState().account?.profile.user_id, 'userB')
  assert.equal(h.log.signals[0].aborted, true)
})

test('an account with no roles stays signed in with roles [] (the UI must ask for a role)', async () => {
  const h = harness(signedIn('u1'))
  h.behaviour.getMe = async () => profile('u1', [], { full_name: null, phone: null })
  h.controller.start()
  await flush()
  const account = h.controller.getState().account
  assert.equal(account?.status === 'ready' && account.profile.roles.length, 0)
})

test('role activation: the backend response is the new truth; multi-role works; admin is never requested', async () => {
  const h = harness(signedIn('u1'))
  h.behaviour.getMe = async () => profile('u1', [])
  h.controller.start()
  await flush()
  h.behaviour.activateRole = async (role) => profile('u1', [role as 'tenant'])
  assert.deepEqual(await h.controller.activateRole('tenant'), { ok: true })
  h.behaviour.activateRole = async () => profile('u1', ['tenant', 'landlord'])
  assert.deepEqual(await h.controller.activateRole('landlord'), { ok: true })
  const account = h.controller.getState().account
  assert.deepEqual(account?.status === 'ready' && account.profile.roles, ['tenant', 'landlord'])
  assert.deepEqual(h.log.activate, ['tenant', 'landlord'])
})

for (const [status, code] of [[403, 'FORBIDDEN'], [422, 'VALIDATION_ERROR'], [503, 'DEPENDENCY_UNAVAILABLE']] as const) {
  test(`role activation / profile update backend ${status}: safe failure, cached profile untouched`, async () => {
    const h = harness(signedIn('u1'))
    h.controller.start()
    await flush()
    const before = h.controller.getState().account
    h.behaviour.activateRole = async () => { throw apiError(status, code) }
    h.behaviour.patchMe = async () => { throw apiError(status, code) }
    for (const run of [() => h.controller.activateRole('landlord'), () => h.controller.updateProfile({ full_name: 'X' })]) {
      const result = await run()
      assert.equal(result.ok, false)
      if (!result.ok) {
        assert.equal(result.httpStatus, status)
        assert.ok(result.message.length > 0)
      }
    }
    assert.equal(h.controller.getState().account, before)
    assert.equal(h.controller.getState().status, 'signed_in')
  })
}

test('a 401 while updating the profile expires the session', async () => {
  const h = harness(signedIn('u1'))
  h.controller.start()
  await flush()
  h.behaviour.patchMe = async () => { throw apiError(401, 'AUTHENTICATION_REQUIRED') }
  await h.controller.updateProfile({ full_name: 'X' })
  assert.equal(h.controller.getState().status, 'signed_out')
  assert.equal(h.controller.getState().notice, 'session_expired')
})

test('profile update sends only supported fields and stores the backend answer', async () => {
  const h = harness(signedIn('u1'))
  h.controller.start()
  await flush()
  h.behaviour.patchMe = async () => profile('u1', ['tenant'], { full_name: 'Tên mới' })
  assert.deepEqual(await h.controller.updateProfile({ full_name: 'Tên mới' }), { ok: true })
  assert.deepEqual(h.log.patch, [{ full_name: 'Tên mới' }])
  const account = h.controller.getState().account
  assert.equal(account?.status === 'ready' && account.profile.full_name, 'Tên mới')
})

test('registration hints fill an EMPTY profile once, normalized; existing data is never overwritten', async () => {
  const empty = harness(signedIn('u1', 'a@b.vn', { fullName: 'Nguyễn Văn A', phone: '0901 234 567' }))
  empty.behaviour.getMe = async () => profile('u1', [], { full_name: null, phone: null })
  empty.controller.start()
  await flush()
  assert.deepEqual(empty.log.patch, [{ full_name: 'Nguyễn Văn A', phone: '0901234567' }])

  const filled = harness(signedIn('u2', 'c@d.vn', { fullName: 'Hint Name', phone: '0911111111' }))
  filled.behaviour.getMe = async () => profile('u2', ['tenant'], { full_name: 'Existing', phone: '0922222222' })
  filled.controller.start()
  await flush()
  assert.deepEqual(filled.log.patch, [])

  const badPhone = harness(signedIn('u3', 'e@f.vn', { fullName: 'Hint', phone: '12345' }))
  badPhone.behaviour.getMe = async () => profile('u3', [], { full_name: null, phone: null })
  badPhone.controller.start()
  await flush()
  assert.deepEqual(badPhone.log.patch, [{ full_name: 'Hint' }])
})

test('a failing hint update is ignored (best effort) and the account still becomes ready', async () => {
  const h = harness(signedIn('u1', 'a@b.vn', { fullName: 'Hint', phone: null }))
  h.behaviour.getMe = async () => profile('u1', [], { full_name: null })
  h.behaviour.patchMe = async () => { throw apiError(422, 'VALIDATION_ERROR') }
  h.controller.start()
  await flush()
  assert.equal(h.controller.getState().account?.status, 'ready')
})

test('after stop() no further session event changes the state', async () => {
  const h = harness()
  const stop = h.controller.start()
  await flush()
  stop()
  h.emit('signed_in', signedIn('u1'))
  await flush()
  assert.equal(h.controller.getState().status, 'signed_out')
})

test('subscribers are notified and can unsubscribe', async () => {
  const h = harness()
  let notified = 0
  const unsubscribe = h.controller.subscribe(() => { notified += 1 })
  h.controller.start()
  await flush()
  assert.ok(notified > 0)
  const count = notified
  unsubscribe()
  h.emit('signed_in', signedIn('u1'))
  assert.equal(notified, count)
})

// ---- transient account-load failures: bounded automatic retry of GET /me (hypothesis: a cold backend makes the first call fail) ----
const networkError = (code = 'NETWORK_ERROR') => new ApiError({ kind: 'network', status: 0, code })

/** Fake sleep: records the delays. `manual` keeps each wait pending until `release()` or until the controller aborts it. */
function fakeSleep(manual = false) {
  const delays: number[] = []
  const waiting = new Set<() => void>()
  const sleep = (ms: number, signal: AbortSignal) => {
    delays.push(ms)
    if (!manual) return Promise.resolve()
    return new Promise<void>((resolve) => {
      const done = () => { waiting.delete(done); signal.removeEventListener('abort', done); resolve() }
      waiting.add(done)
      if (signal.aborted) done()
      else signal.addEventListener('abort', done, { once: true })
    })
  }
  return { delays, sleep, pending: () => waiting.size, release: () => { for (const done of [...waiting]) done() } }
}
const failThenSucceed = (failures: unknown[]) => {
  let call = 0
  return async () => { const failure = failures[call++]; if (failure !== undefined) throw failure; return profile('u1', ['tenant']) }
}

test('retry: one network failure then success => ready without user action, session stays signed_in, delay is 1500 ms', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = failThenSucceed([networkError()])
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 2)
  assert.equal(h.controller.getState().status, 'signed_in')
  assert.equal(h.controller.getState().account?.status, 'ready')
  assert.deepEqual(sleeper.delays, [1500])
  assert.equal(h.log.signOut, 0)
})

test('retry: 503 then 503 then success => ready after 3 calls, delays 1500 then 3000', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = failThenSucceed([apiError(503, 'X'), apiError(503, 'X')])
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 3)
  assert.equal(h.controller.getState().account?.status, 'ready')
  assert.deepEqual(sleeper.delays, [1500, 3000])
})

test('retry: 502 and 504 are transient too', async () => {
  for (const status of [502, 504]) {
    const h = harness(signedIn('u1'), { sleep: fakeSleep().sleep })
    h.behaviour.getMe = failThenSucceed([apiError(status, 'X')])
    h.controller.start()
    await flush()
    assert.equal(h.log.getMe, 2, `status ${status}`)
    assert.equal(h.controller.getState().account?.status, 'ready')
  }
})

test('retry: three transient failures => error with the last status after exactly 3 calls; manual refresh then succeeds', async () => {
  const h = harness(signedIn('u1'), { sleep: fakeSleep().sleep })
  h.behaviour.getMe = failThenSucceed([apiError(503, 'A'), apiError(502, 'B'), apiError(504, 'C')])
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 3)
  const account = h.controller.getState().account
  assert.ok(account?.status === 'error' && account.httpStatus === 504 && account.code === 'C')
  assert.equal(h.controller.getState().status, 'signed_in')
  await h.controller.refreshAccount()
  assert.equal(h.log.getMe, 4)
  assert.equal(h.controller.getState().account?.status, 'ready')
})

test('no retry after REQUEST_TIMEOUT: exactly one call, then the error state', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw networkError('REQUEST_TIMEOUT') }
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 1)
  assert.deepEqual(sleeper.delays, [])
  assert.equal(h.controller.getState().account?.status, 'error')
})

test('no retry for 500, 403, 404 or an invalid response: exactly one call', async () => {
  const cases = [apiError(500, 'X'), apiError(403, 'FORBIDDEN'), apiError(404, 'NOT_FOUND'), new ApiError({ kind: 'invalid_response', status: 200, code: 'INVALID_RESPONSE' })]
  for (const failure of cases) {
    const sleeper = fakeSleep()
    const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
    h.behaviour.getMe = async () => { throw failure }
    h.controller.start()
    await flush()
    assert.equal(h.log.getMe, 1)
    assert.deepEqual(sleeper.delays, [])
    assert.equal(h.controller.getState().account?.status, 'error')
    assert.equal(h.controller.getState().status, 'signed_in')
  }
})

test('401 still expires the session at once, with no retry', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw apiError(401, 'UNAUTHORIZED') }
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 1)
  assert.deepEqual(sleeper.delays, [])
  assert.equal(h.controller.getState().status, 'signed_out')
  assert.equal(h.controller.getState().notice, 'session_expired')
})

test('a 401 on a retry attempt also expires the session', async () => {
  const h = harness(signedIn('u1'), { sleep: fakeSleep().sleep })
  h.behaviour.getMe = failThenSucceed([networkError(), apiError(401, 'UNAUTHORIZED')])
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 2)
  assert.equal(h.controller.getState().status, 'signed_out')
})

test('sign-out during the retry wait: no further GET /me, no state overwrite, no pending wait', async () => {
  const sleeper = fakeSleep(true)
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw networkError() }
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 1)
  assert.equal(sleeper.pending(), 1)
  await h.controller.signOut()
  await flush()
  assert.equal(sleeper.pending(), 0)
  sleeper.release()
  await flush()
  assert.equal(h.log.getMe, 1)
  assert.equal(h.controller.getState().status, 'signed_out')
  assert.equal(h.controller.getState().account, null)
})

test('a different user arriving during the retry wait cancels the old chain', async () => {
  const sleeper = fakeSleep(true)
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw networkError() }
  h.controller.start()
  await flush()
  h.behaviour.getMe = async () => profile('u2', ['landlord'])
  h.emit('signed_in', signedIn('u2'))
  await flush()
  sleeper.release()
  await flush()
  assert.equal(h.log.getMe, 2) // 1 for u1, 1 for u2; the u1 chain never made its second attempt
  assert.deepEqual(h.controller.getState().account, { status: 'ready', profile: profile('u2', ['landlord']) })
})

test('stopping the controller during the wait cancels the chain', async () => {
  const sleeper = fakeSleep(true)
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw networkError() }
  const stop = h.controller.start()
  await flush()
  stop()
  assert.equal(sleeper.pending(), 0)
  sleeper.release()
  await flush()
  assert.equal(h.log.getMe, 1)
})

test('duplicate SIGNED_IN + INITIAL_SESSION for the same user: one chain, never two GET /me in flight', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  let inFlight = 0, maxInFlight = 0
  const inner = failThenSucceed([networkError(), networkError()])
  h.behaviour.getMe = async () => { inFlight += 1; maxInFlight = Math.max(maxInFlight, inFlight); try { await flush(); return await inner() } finally { inFlight -= 1 } }
  h.controller.start()
  h.emit('signed_in', signedIn('u1'))
  h.emit('initial', signedIn('u1'))
  await new Promise((resolve) => setTimeout(resolve, 100))
  assert.equal(h.log.getMe, 3)
  assert.equal(maxInFlight, 1)
  assert.equal(h.controller.getState().account?.status, 'ready')
})

test('stale result: a manual refresh supersedes an older attempt that fails late', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  const first = deferred<BackendProfile>()
  h.behaviour.getMe = () => first.promise
  h.controller.start()
  await flush()
  h.behaviour.getMe = async () => profile('u1', ['landlord'])
  await h.controller.refreshAccount()
  first.reject(networkError()) // late failure of the old generation: must neither retry nor overwrite
  await flush()
  assert.equal(h.log.getMe, 2)
  assert.deepEqual(sleeper.delays, [])
  assert.deepEqual(h.controller.getState().account, { status: 'ready', profile: profile('u1', ['landlord']) })
})

test('manual refreshAccount after an error starts a fresh chain with the full retry budget', async () => {
  const sleeper = fakeSleep()
  const h = harness(signedIn('u1'), { sleep: sleeper.sleep })
  h.behaviour.getMe = async () => { throw apiError(503, 'X') }
  h.controller.start()
  await flush()
  assert.equal(h.log.getMe, 3)
  await h.controller.refreshAccount()
  assert.equal(h.log.getMe, 6)
  assert.deepEqual(sleeper.delays, [1500, 3000, 1500, 3000])
})

test('the default sleep really waits for retryDelaysMs', async () => {
  const h = harness(signedIn('u1'), { retryDelaysMs: [5] })
  h.behaviour.getMe = failThenSucceed([networkError()])
  h.controller.start()
  await new Promise((resolve) => setTimeout(resolve, 60))
  assert.equal(h.log.getMe, 2)
  assert.equal(h.controller.getState().account?.status, 'ready')
})
