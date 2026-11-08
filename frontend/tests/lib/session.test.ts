import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { AuthChangeEvent, Session } from '@supabase/supabase-js'
import { AuthSessionError, createAuthSession, type AuthClientLike, type AuthEvent } from '../../src/lib/auth/session.ts'

const CONFIGURED = { configured: true as const, config: { url: 'http://127.0.0.1:54321', anonKey: 'public' } }
const UNCONFIGURED = { configured: false as const, missing: ['VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY'] }
const TOKEN = 'ACCESS-TOKEN-SECRET.payload.signature'
const SESSION = { access_token: TOKEN, refresh_token: 'REFRESH-SECRET', expires_at: 1_900_000_000, user: { id: 'user-1', email: 'private@example.test', user_metadata: { full_name: 'Nguyễn Văn A', phone: '0901234567', role: 'admin' } } } as unknown as Session

type Callback = (event: AuthChangeEvent, session: Session | null) => void

function fakeClient(options: { session?: Session | null; error?: unknown; throws?: boolean; signOutError?: unknown; signOutThrows?: boolean } = {}) {
  const state = { subscribers: [] as Callback[], unsubscribed: 0, signOutScopes: [] as unknown[] }
  const client: AuthClientLike = {
    auth: {
      async getSession() {
        if (options.throws) throw new Error('SDK message with TOKEN')
        return { data: { session: options.session ?? null }, error: options.error ?? null }
      },
      onAuthStateChange(callback) {
        state.subscribers.push(callback)
        return { data: { subscription: { unsubscribe: () => { state.unsubscribed += 1 } } } }
      },
      async signOut(opts) {
        state.signOutScopes.push(opts?.scope)
        if (options.signOutThrows) throw new Error('boom')
        return { error: options.signOutError ?? null }
      },
    },
  }
  return { client, state }
}

const configured = (client: AuthClientLike | null) => createAuthSession({ getClient: () => client, getConfigStatus: () => (client ? CONFIGURED : UNCONFIGURED) })
const tick = () => new Promise((resolve) => setTimeout(resolve, 5))

function captureConsole() {
  const lines: string[] = []
  const original = { ...console }
  for (const name of ['log', 'info', 'warn', 'error', 'debug'] as const) console[name] = (...args: unknown[]) => { lines.push(args.map(String).join(' ')) }
  return { lines, restore: () => Object.assign(console, original) }
}

test('unconfigured is reported as unconfigured, never as signed out', async () => {
  const { getAuthSnapshot, getAccessToken, onAuthChange, signOut } = configured(null)
  assert.deepEqual(await getAuthSnapshot(), { status: 'unconfigured', missing: UNCONFIGURED.missing })
  assert.equal(await getAccessToken(), null)
  const unsubscribe = onAuthChange(() => assert.fail('no events without configuration'))
  unsubscribe()
  assert.deepEqual(await signOut(), { status: 'unconfigured' })
})

test('configured but unauthenticated: signed_out, no token', async () => {
  const { client } = fakeClient({ session: null })
  const { getAuthSnapshot, getAccessToken } = configured(client)
  assert.deepEqual(await getAuthSnapshot(), { status: 'signed_out' })
  assert.equal(await getAccessToken(), null)
})

test('signed in: the token is returned on request only, the snapshot carries no secrets', async () => {
  const { client } = fakeClient({ session: SESSION })
  const { getAuthSnapshot, getAccessToken } = configured(client)
  const snapshot = await getAuthSnapshot()
  // The snapshot carries the user's own email and registration hints, never a token; a role in metadata is ignored.
  assert.deepEqual(snapshot, { status: 'signed_in', userId: 'user-1', email: 'private@example.test', profileHints: { fullName: 'Nguyễn Văn A', phone: '0901234567' }, expiresAt: 1_900_000_000 })
  const printed = JSON.stringify(snapshot)
  for (const secret of [TOKEN, 'REFRESH-SECRET', 'admin']) assert.equal(printed.includes(secret), false)
  assert.equal(await getAccessToken(), TOKEN)
})

test('a failing session read throws a safe AuthSessionError (no token, no SDK message)', async () => {
  for (const options of [{ throws: true }, { error: new Error('SDK message with TOKEN') }]) {
    const { getAuthSnapshot, getAccessToken } = configured(fakeClient(options).client)
    for (const read of [getAuthSnapshot, getAccessToken]) {
      await assert.rejects(read(), (error: unknown) => {
        assert.ok(error instanceof AuthSessionError)
        assert.equal(error.code, 'SESSION_READ_FAILED')
        assert.equal(error.message.includes('TOKEN'), false)
        return true
      })
    }
  }
})

test('sign-in, token-refresh and sign-out events are mapped and delivered outside the SDK callback', async () => {
  const { client, state } = fakeClient()
  const events: AuthEvent[] = []
  configured(client).onAuthChange((event) => events.push(event))
  const [emit] = state.subscribers
  emit('INITIAL_SESSION', null)
  emit('SIGNED_IN', SESSION)
  emit('TOKEN_REFRESHED', SESSION)
  emit('USER_UPDATED', SESSION)
  emit('PASSWORD_RECOVERY', SESSION)
  emit('SIGNED_OUT', null)
  assert.equal(events.length, 0, 'the listener must not run inside the SDK callback (deadlock-safe)')
  await tick()
  assert.deepEqual(events.map((event) => event.kind), ['initial', 'signed_in', 'token_refreshed', 'other', 'password_recovery', 'signed_out'])
  assert.equal(events[1].snapshot.status, 'signed_in')
  assert.deepEqual(events[5].snapshot, { status: 'signed_out' })
  assert.equal(JSON.stringify(events).includes(TOKEN), false)
})

test('the subscription is cleaned up and nothing is delivered after unsubscribing', async () => {
  const { client, state } = fakeClient()
  const events: AuthEvent[] = []
  const unsubscribe = configured(client).onAuthChange((event) => events.push(event))
  const [emit] = state.subscribers
  emit('SIGNED_IN', SESSION) // queued, then unsubscribed before delivery
  unsubscribe()
  emit('SIGNED_OUT', null)
  await tick()
  assert.equal(state.unsubscribed, 1)
  assert.deepEqual(events, [])
})

test('sign-out is local, never throws, and reports failure without SDK details', async () => {
  const ok = fakeClient()
  assert.deepEqual(await configured(ok.client).signOut(), { status: 'signed_out' })
  assert.deepEqual(ok.state.signOutScopes, ['local'])
  assert.deepEqual(await configured(fakeClient({ signOutError: new Error('network') }).client).signOut(), { status: 'failed' })
  assert.deepEqual(await configured(fakeClient({ signOutThrows: true }).client).signOut(), { status: 'failed' })
})

test('nothing is ever logged (tokens and user data stay out of the console)', async () => {
  const spy = captureConsole()
  try {
    const { client, state } = fakeClient({ session: SESSION })
    const session = configured(client)
    await session.getAuthSnapshot()
    await session.getAccessToken()
    session.onAuthChange(() => {})
    state.subscribers[0]('SIGNED_IN', SESSION)
    await tick()
    await session.signOut()
    await assert.rejects(configured(fakeClient({ throws: true }).client).getAccessToken())
  } finally {
    spy.restore()
  }
  assert.deepEqual(spy.lines, [])
})
