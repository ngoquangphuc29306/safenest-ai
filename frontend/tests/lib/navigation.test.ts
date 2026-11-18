// MOCK_VERIFIED: pure guard table; real authorization is the backend's job.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { activeRoleOf, isAdminOnly, landingFor, pathByScreen, resolveScreen, screenForPath, type GuardInput } from '../../src/app/navigation.ts'

const base: GuardInput = { requested: 'safe-room', status: 'signed_out', recovery: false, account: null, preferredRole: null, previewEnabled: false }
const ready = (...roles: Array<'tenant' | 'landlord' | 'admin'>) => ({ status: 'ready' as const, roles })
const screenOf = (over: Partial<GuardInput>) => resolveScreen({ ...base, ...over }).screen

test('production: signed-out users never see signed-in screens', () => {
  for (const requested of ['safe-room', 'ai-review', 'contracts', 'account', 'home', 'landlord-home', 'role-selection'] as const)
    assert.equal(screenOf({ requested }), 'onboarding', requested)
  for (const requested of ['login', 'register', 'forgot-password', 'confirm-email', 'onboarding'] as const)
    assert.equal(screenOf({ requested }), requested)
  assert.equal(screenOf({ requested: 'reset-password' }), 'login')
})

test('unconfigured Supabase behaves as signed out', () => {
  assert.equal(screenOf({ status: 'unconfigured', requested: 'account' }), 'onboarding')
})

test('preview only opens screens when explicitly enabled and not signed in', () => {
  assert.equal(screenOf({ previewEnabled: true, requested: 'home' }), 'home')
  assert.equal(screenOf({ previewEnabled: true, requested: 'landlord-home' }), 'landlord-home')
  const real = { status: 'signed_in' as const, account: ready('tenant'), previewEnabled: true }
  assert.equal(screenOf({ ...real, requested: 'search' }), 'safe-room', 'a real session never sees fixture screens')
})

test('loading: public screens render, everything else waits (no flash of protected content)', () => {
  assert.equal(screenOf({ status: 'loading', requested: 'login' }), 'login')
  assert.equal(screenOf({ status: 'loading', requested: 'account' }), 'session-loading')
  assert.equal(screenOf({ status: 'loading', requested: 'reset-password' }), 'session-loading')
})

test('signed in: account loading / error screens', () => {
  assert.equal(screenOf({ status: 'signed_in', account: null }), 'session-loading')
  assert.equal(screenOf({ status: 'signed_in', account: { status: 'loading' } }), 'session-loading')
  assert.equal(screenOf({ status: 'signed_in', account: { status: 'error' } }), 'account-error')
})

test('signed in without a role must choose one first', () => {
  for (const requested of ['safe-room', 'account', 'login'] as const)
    assert.equal(screenOf({ status: 'signed_in', account: ready(), requested }), 'role-selection')
  assert.equal(screenOf({ status: 'signed_in', account: ready('admin'), requested: 'safe-room' }), 'admin-moderation', 'an admin-only account lands on moderation, not role selection')
})

test('admin moderation navigation table (design B4)', () => {
  const s = { status: 'signed_in' as const }
  assert.equal(screenForPath('/admin/moderation'), 'admin-moderation')
  assert.equal(pathByScreen['admin-moderation'], '/admin/moderation')
  assert.equal(screenOf({ ...s, account: ready('admin'), requested: 'admin-moderation' }), 'admin-moderation')
  for (const requested of ['home', 'safe-room', 'contracts', 'account', 'landlord-home', 'role-selection', 'login'] as const)
    assert.equal(screenOf({ ...s, account: ready('admin'), requested }), 'admin-moderation', `admin-only ${requested}`)
  assert.equal(screenOf({ ...s, account: ready('tenant', 'admin'), requested: 'admin-moderation' }), 'admin-moderation')
  assert.equal(screenOf({ ...s, account: ready('tenant', 'admin'), requested: 'home' }), 'home')
  assert.equal(screenOf({ ...s, account: ready('landlord', 'admin'), requested: 'landlord-home' }), 'landlord-home')
  assert.equal(screenOf({ ...s, account: ready('tenant'), requested: 'admin-moderation' }), 'safe-room')
  assert.equal(screenOf({ ...s, account: ready(), requested: 'admin-moderation' }), 'role-selection')
  for (const previewEnabled of [false, true])
    assert.equal(screenOf({ previewEnabled, requested: 'admin-moderation' }), 'onboarding', `signed out preview=${previewEnabled}`)
  assert.equal(isAdminOnly(['admin']), true)
  assert.equal(isAdminOnly(['tenant', 'admin']), false)
  assert.equal(isAdminOnly(['landlord', 'admin']), false)
  assert.equal(isAdminOnly(['tenant']), false)
  assert.equal(isAdminOnly([]), false)
})

test('tenant lands on SafeRoom, cannot open landlord screens', () => {
  const s = { status: 'signed_in' as const, account: ready('tenant') }
  assert.equal(screenOf({ ...s, requested: 'login' }), 'safe-room')
  assert.equal(screenOf({ ...s, requested: 'contracts' }), 'contracts')
  assert.equal(screenOf({ ...s, requested: 'account' }), 'account')
  assert.equal(screenOf({ ...s, requested: 'landlord-rooms' }), 'safe-room')
})

test('landlord lands on landlord home, cannot open tenant screens', () => {
  const s = { status: 'signed_in' as const, account: ready('landlord') }
  assert.equal(screenOf({ ...s, requested: 'register' }), 'landlord-home')
  assert.equal(screenOf({ ...s, requested: 'landlord-rooms' }), 'landlord-rooms')
  assert.equal(screenOf({ ...s, requested: 'ai-review' }), 'landlord-home')
})

test('multi-role: preferred view wins only if the backend granted it', () => {
  const s = { status: 'signed_in' as const, account: ready('tenant', 'landlord') }
  assert.equal(screenOf({ ...s, requested: 'login', preferredRole: 'landlord' }), 'landlord-home')
  assert.equal(screenOf({ ...s, requested: 'login' }), 'safe-room')
  assert.equal(screenOf({ ...s, requested: 'landlord-home' }), 'landlord-home')
  assert.equal(screenOf({ status: 'signed_in', account: ready('tenant'), requested: 'login', preferredRole: 'landlord' }), 'safe-room')
  assert.equal(activeRoleOf(['tenant'], 'landlord'), 'tenant')
  assert.equal(landingFor(['landlord'], null), 'landlord-home')
})

test('recovery forces the reset-password screen and nothing else', () => {
  const s = { status: 'signed_in' as const, recovery: true, account: ready('tenant') }
  for (const requested of ['safe-room', 'account', 'login'] as const) assert.equal(screenOf({ ...s, requested }), 'reset-password')
})

test('resolved path matches the screen so the URL can be corrected', () => {
  assert.equal(resolveScreen({ ...base, status: 'signed_in', account: ready('tenant'), requested: 'landlord-home' }).path, '/safe-room')
  assert.equal(resolveScreen({ ...base, requested: 'account' }).path, '/')
})

test('deep links map only known paths', () => {
  assert.equal(screenForPath('/safe-room'), 'safe-room')
  assert.equal(screenForPath('/landlord/rooms'), 'landlord-rooms')
  assert.equal(screenForPath('/rooms/abc'), 'room-detail')
  assert.equal(screenForPath('/__proto__'), null)
  assert.equal(screenForPath('/nope'), null)
  assert.equal(screenForPath('//evil.com'), null)
})

test('signed in: no fixture preview route renders for any role, preview flag on or off (Review Focus 1)', () => {
  const previewOnly = ['search', 'search-results'] as const
  const accounts = [[ready('tenant'), 'safe-room'], [ready('landlord'), 'landlord-home'], [ready('tenant', 'landlord'), 'safe-room']] as const
  for (const [account, landing] of accounts)
    for (const previewEnabled of [false, true])
      for (const requested of previewOnly)
        assert.equal(screenOf({ status: 'signed_in', account, previewEnabled, requested }), landing, `${account.roles.join('+')} preview=${previewEnabled} ${requested}`)
  for (const path of ['/search', '/search/results']) {
    const requested = screenForPath(path)
    assert.ok(requested, path)
    assert.equal(resolveScreen({ ...base, status: 'signed_in', account: ready('tenant'), previewEnabled: true, requested }).path, '/safe-room', path)
  }
})

test('home: a signed-in tenant may open /home; SafeRoom stays the landing screen; landlord-only accounts cannot', () => {
  assert.equal(screenForPath('/home'), 'home')
  for (const previewEnabled of [false, true]) {
    for (const account of [ready('tenant'), ready('tenant', 'landlord')])
      assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account, previewEnabled, requested: 'home' }), { screen: 'home', path: '/home' })
    assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account: ready('landlord'), previewEnabled, requested: 'home' }), { screen: 'landlord-home', path: '/landlord' })
    assert.equal(screenOf({ status: 'signed_in', account: ready(), previewEnabled, requested: 'home' }), 'role-selection')
  }
  assert.equal(landingFor(['tenant'], null), 'safe-room', 'the landing screen after sign-in is unchanged')
  assert.equal(screenOf({ status: 'signed_in', account: ready('tenant'), requested: 'login' }), 'safe-room')
  assert.deepEqual(resolveScreen({ ...base, status: 'loading', requested: 'home' }), { screen: 'session-loading', path: null }, 'refresh on /home waits for the session')
  assert.equal(screenOf({ requested: 'home' }), 'onboarding', 'signed out in production')
  assert.equal(screenOf({ requested: 'home', previewEnabled: true }), 'home', 'signed-out preview keeps its fixture home')
})

test('room detail: a real tenant session may open it; the URL is left alone so the id survives', () => {
  const requested = screenForPath('/rooms/11111111-1111-4111-8111-111111111111')
  assert.equal(requested, 'room-detail')
  for (const previewEnabled of [false, true]) {
    for (const account of [ready('tenant'), ready('tenant', 'landlord')])
      assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account, previewEnabled, requested: 'room-detail' }), { screen: 'room-detail', path: null })
    assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account: ready('tenant', 'landlord'), preferredRole: 'landlord', previewEnabled, requested: 'room-detail' }), { screen: 'room-detail', path: null })
    // A landlord-only account has no tenant screens: it goes to its landing screen and the URL is corrected.
    assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account: ready('landlord'), previewEnabled, requested: 'room-detail' }), { screen: 'landlord-home', path: '/landlord' })
    assert.equal(screenOf({ status: 'signed_in', account: ready(), previewEnabled, requested: 'room-detail' }), 'role-selection')
  }
  // Session still being restored (refresh on /rooms/<id>): wait without touching the URL.
  assert.deepEqual(resolveScreen({ ...base, status: 'loading', requested: 'room-detail' }), { screen: 'session-loading', path: null })
  assert.deepEqual(resolveScreen({ ...base, status: 'signed_in', account: { status: 'loading' }, requested: 'room-detail' }), { screen: 'session-loading', path: null })
  // Signed out in production: the public entry; in the development preview: the fixture page.
  assert.equal(screenOf({ requested: 'room-detail' }), 'onboarding')
  assert.equal(screenOf({ requested: 'room-detail', previewEnabled: true }), 'room-detail')
})

test('signed out in production: preview routes fall back to onboarding even by deep link', () => {
  for (const path of ['/home', '/search', '/search/results', '/rooms/abc', '/safe-room', '/landlord'])
    assert.equal(screenOf({ requested: screenForPath(path)! }), 'onboarding', path)
})
