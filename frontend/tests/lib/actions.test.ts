// MOCK_VERIFIED: Supabase Auth calls are simulated with a fake client; nothing here talks to a real Supabase.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { AuthError, Session, User } from '@supabase/supabase-js'
import { authFailureMessage, createAuthActions, failureCodeOf, type AuthActionsClientLike } from '../../src/lib/auth/actions.ts'

const CONFIGURED = { configured: true as const, config: { url: 'http://127.0.0.1:54321', anonKey: 'public' } }
const UNCONFIGURED = { configured: false as const, missing: ['VITE_SUPABASE_URL'] }
const sdkError = (code: string, status = 400, name = 'AuthApiError') => Object.assign(new Error('SDK MESSAGE with secret-token'), { code, status, name }) as unknown as AuthError
const SESSION = { access_token: 'TOKEN' } as unknown as Session

type Calls = { signIn: unknown[]; signUp: unknown[]; reset: unknown[]; update: unknown[] }
function fakeClient(overrides: Partial<AuthActionsClientLike['auth']> = {}) {
  const calls: Calls = { signIn: [], signUp: [], reset: [], update: [] }
  const client: AuthActionsClientLike = {
    auth: {
      async signInWithPassword(credentials) { calls.signIn.push(credentials); return { data: { session: SESSION }, error: null } },
      async signUp(credentials) { calls.signUp.push(credentials); return { data: { session: null, user: { identities: [{}] } as unknown as User }, error: null } },
      async resetPasswordForEmail(email, options) { calls.reset.push({ email, options }); return { error: null } },
      async updateUser(attributes) { calls.update.push(attributes); return { error: null } },
      ...overrides,
    },
  }
  return { client, calls }
}
const actionsFor = (client: AuthActionsClientLike | null) =>
  createAuthActions({ getClient: () => client, getConfigStatus: () => (client ? CONFIGURED : UNCONFIGURED), redirectUrl: () => 'http://localhost:5173/' })

function captureConsole() {
  const lines: string[] = []
  const original = { ...console }
  for (const name of ['log', 'info', 'warn', 'error', 'debug'] as const) console[name] = (...args: unknown[]) => { lines.push(args.map(String).join(' ')) }
  return { lines, restore: () => Object.assign(console, original) }
}

test('login success: email is trimmed, password is passed unchanged', async () => {
  const { client, calls } = fakeClient()
  assert.deepEqual(await actionsFor(client).signIn('  a@b.vn ', ' secret pass '), { ok: true, value: null })
  assert.deepEqual(calls.signIn, [{ email: 'a@b.vn', password: ' secret pass ' }])
})

test('incorrect credentials give one uniform message that never contains the SDK text', async () => {
  const { client } = fakeClient({ async signInWithPassword() { return { data: { session: null }, error: sdkError('invalid_credentials') } } })
  const result = await actionsFor(client).signIn('a@b.vn', 'wrong')
  assert.deepEqual(result, { ok: false, code: 'invalid_credentials', message: authFailureMessage.invalid_credentials })
  assert.equal(JSON.stringify(result).includes('secret-token'), false)
})

test('login failure codes: unconfirmed email, rate limit, network, thrown errors, no session', async () => {
  const cases: Array<[Partial<AuthActionsClientLike['auth']>, string]> = [
    [{ async signInWithPassword() { return { data: { session: null }, error: sdkError('email_not_confirmed') } } }, 'email_not_confirmed'],
    [{ async signInWithPassword() { return { data: { session: null }, error: sdkError('over_request_rate_limit', 429) } } }, 'rate_limited'],
    [{ async signInWithPassword() { return { data: { session: null }, error: sdkError('', 429) } } }, 'rate_limited'],
    [{ async signInWithPassword() { return { data: { session: null }, error: sdkError('', 0, 'AuthRetryableFetchError') } } }, 'network'],
    [{ async signInWithPassword() { throw new TypeError('fetch failed') } }, 'unknown'],
    [{ async signInWithPassword() { return { data: { session: null }, error: null } } }, 'unknown'],
  ]
  for (const [overrides, code] of cases) {
    const result = await actionsFor(fakeClient(overrides).client).signIn('a@b.vn', 'x')
    assert.equal(result.ok, false)
    if (!result.ok) assert.equal(result.code, code)
  }
})

test('missing configuration is a distinct failure and never reaches the SDK', async () => {
  for (const run of [(a: ReturnType<typeof actionsFor>) => a.signIn('a@b.vn', 'x'), (a: ReturnType<typeof actionsFor>) => a.signUp({ email: 'a@b.vn', password: 'x', fullName: 'A', phone: '' }), (a: ReturnType<typeof actionsFor>) => a.requestPasswordReset('a@b.vn'), (a: ReturnType<typeof actionsFor>) => a.updatePassword('x')]) {
    const result = await run(actionsFor(null))
    assert.deepEqual(result, { ok: false, code: 'unconfigured', message: authFailureMessage.unconfigured })
  }
})

test('registration with a session (email confirmation off): sessionCreated is true; profile hints go to metadata, no role', async () => {
  const calls2: unknown[] = []
  const { client } = fakeClient({ async signUp(credentials) { calls2.push(credentials); return { data: { session: SESSION, user: null }, error: null } } })
  const result = await actionsFor(client).signUp({ email: ' New@B.vn ', password: 'Abcd1234', fullName: ' Nguyễn A ', phone: '0901234567' })
  assert.deepEqual(result, { ok: true, value: { sessionCreated: true } })
  assert.deepEqual(calls2, [{ email: 'New@B.vn', password: 'Abcd1234', options: { data: { full_name: 'Nguyễn A', phone: '0901234567' }, emailRedirectTo: 'http://localhost:5173/' } }])
  assert.equal(JSON.stringify(calls2).includes('role'), false, 'no role or privilege is requested at sign-up')
})

test('registration needing email confirmation: no session, and an existing email looks exactly the same', async () => {
  const fresh = await actionsFor(fakeClient().client).signUp({ email: 'a@b.vn', password: 'Abcd1234', fullName: 'A', phone: '' })
  const existing = await actionsFor(fakeClient({ async signUp() { return { data: { session: null, user: { identities: [] } as unknown as User }, error: null } } }).client).signUp({ email: 'a@b.vn', password: 'Abcd1234', fullName: 'A', phone: '' })
  assert.deepEqual(fresh, { ok: true, value: { sessionCreated: false } })
  assert.deepEqual(existing, fresh)
})

test('registration failures: weak password, existing user, invalid email, signup disabled, rate limit', async () => {
  const cases: Array<[string, number, string]> = [['weak_password', 422, 'weak_password'], ['user_already_exists', 422, 'user_exists'], ['email_address_invalid', 400, 'invalid_email'], ['signup_disabled', 422, 'signup_disabled'], ['over_email_send_rate_limit', 429, 'rate_limited']]
  for (const [sdkCode, status, code] of cases) {
    const result = await actionsFor(fakeClient({ async signUp() { return { data: { session: null, user: null }, error: sdkError(sdkCode, status) } } }).client).signUp({ email: 'a@b.vn', password: 'x', fullName: 'A', phone: '' })
    assert.equal(result.ok, false)
    if (!result.ok) assert.equal(result.code, code)
  }
})

test('password recovery request: redirect is the app origin; success only means "requested"', async () => {
  const { client, calls } = fakeClient()
  assert.deepEqual(await actionsFor(client).requestPasswordReset(' a@b.vn '), { ok: true, value: null })
  assert.deepEqual(calls.reset, [{ email: 'a@b.vn', options: { redirectTo: 'http://localhost:5173/' } }])
})

test('password recovery request does not reveal unknown emails but reports rate limits and outages', async () => {
  const unknown = await actionsFor(fakeClient({ async resetPasswordForEmail() { return { error: sdkError('user_not_found', 400) } } }).client).requestPasswordReset('nobody@b.vn')
  assert.deepEqual(unknown, { ok: true, value: null })
  const limited = await actionsFor(fakeClient({ async resetPasswordForEmail() { return { error: sdkError('over_email_send_rate_limit', 429) } } }).client).requestPasswordReset('a@b.vn')
  assert.equal(limited.ok, false)
  const down = await actionsFor(fakeClient({ async resetPasswordForEmail() { return { error: sdkError('', 0, 'AuthRetryableFetchError') } } }).client).requestPasswordReset('a@b.vn')
  assert.equal(down.ok === false && down.code, 'network')
})

test('password update (recovery completion): success and the failure codes', async () => {
  const { client, calls } = fakeClient()
  assert.deepEqual(await actionsFor(client).updatePassword('NewPass123'), { ok: true, value: null })
  assert.deepEqual(calls.update, [{ password: 'NewPass123' }])
  for (const [code, expected] of [['same_password', 'same_password'], ['weak_password', 'weak_password'], ['session_not_found', 'session_invalid'], ['bad_jwt', 'session_invalid']] as const) {
    const result = await actionsFor(fakeClient({ async updateUser() { return { error: sdkError(code, 422) } } }).client).updatePassword('x')
    assert.equal(result.ok === false && result.code, expected)
  }
})

test('failureCodeOf only reads code/status/name and tolerates junk', () => {
  assert.equal(failureCodeOf(null), 'unknown')
  assert.equal(failureCodeOf('boom'), 'unknown')
  assert.equal(failureCodeOf({ status: 503 }), 'network')
})

test('passwords, tokens and emails are never logged', async () => {
  const spy = captureConsole()
  try {
    const { client } = fakeClient({ async signInWithPassword() { return { data: { session: null }, error: sdkError('invalid_credentials') } } })
    const actions = actionsFor(client)
    await actions.signIn('a@b.vn', 'PASSWORD-SECRET')
    await actions.signUp({ email: 'a@b.vn', password: 'PASSWORD-SECRET', fullName: 'A', phone: '0901234567' })
    await actions.requestPasswordReset('a@b.vn')
    await actions.updatePassword('PASSWORD-SECRET')
  } finally {
    spy.restore()
  }
  assert.deepEqual(spy.lines, [])
})
