// MOCK_VERIFIED: the backend is a mocked fetch; these are the DTO/transport contracts of GET/PATCH /me and POST /me/roles.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createAccountApi, normalizePhone, parseProfile } from '../../src/lib/api/accountApi.ts'
import { ApiError, createApiClient, isApiError } from '../../src/lib/api/client.ts'

const PROFILE = { user_id: '00000000-0000-4000-8000-000000000001', full_name: 'Nguyễn A', phone: '0901234567', phone_sharing_consent_at: null, roles: ['tenant'] }
const envelope = (code: string) => ({ error: { code, message: 'SECRET backend text', request_id: 'r-1', details: {} } })

type Call = { url: string; init: RequestInit; headers: Headers }
function api(respond: (call: Call) => Response) {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, client: createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl }) }
}
const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 })

test('parseProfile accepts the backend Profile DTO, including empty and multiple roles', () => {
  assert.deepEqual(parseProfile(PROFILE).roles, ['tenant'])
  assert.deepEqual(parseProfile({ user_id: 'u' , roles: [] }), { user_id: 'u', full_name: null, phone: null, phone_sharing_consent_at: null, roles: [] })
  assert.deepEqual(parseProfile({ ...PROFILE, roles: ['tenant', 'landlord', 'tenant'] }).roles, ['tenant', 'landlord'])
  assert.deepEqual(parseProfile({ ...PROFILE, roles: ['admin'] }).roles, ['admin'])
})

test('parseProfile rejects anything unexpected instead of guessing', () => {
  for (const bad of [null, [], 'x', {}, { ...PROFILE, user_id: 5 }, { ...PROFILE, roles: 'tenant' }, { ...PROFILE, roles: ['superuser'] }, { ...PROFILE, full_name: 5 }, { ...PROFILE, phone: {} }]) {
    assert.throws(() => parseProfile(bad), (error: unknown) => isApiError(error) && error.kind === 'invalid_response')
  }
})

test('normalizePhone follows the backend rule (optional +, 8-15 digits) after removing separators', () => {
  assert.equal(normalizePhone('0901 234.567'), '0901234567')
  assert.equal(normalizePhone('+84-901-234-567'), '+84901234567')
  assert.equal(normalizePhone('12345'), null)
  assert.equal(normalizePhone('abc'), null)
  assert.equal(normalizePhone('1234567890123456'), null)
})

test('GET /api/v1/me sends the Bearer token and returns the validated profile', async () => {
  const { calls, client } = api(() => ok(PROFILE))
  const profile = await createAccountApi(async () => 'TOKEN.a.b', client).getMe()
  assert.equal(profile.full_name, 'Nguyễn A')
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/me')
  assert.equal(calls[0].init.method, 'GET')
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer TOKEN.a.b')
})

test('PATCH /api/v1/me sends only the supplied supported fields; POST /me/roles sends the role', async () => {
  const { calls, client } = api(() => ok(PROFILE))
  const account = createAccountApi(async () => 'T.t.t', client)
  await account.patchMe({ full_name: 'B' })
  await account.patchMe({ phone: '0901234567', phone_sharing_consent: true })
  await account.activateRole('landlord')
  assert.equal(calls[0].init.method, 'PATCH')
  assert.equal(calls[0].init.body, '{"full_name":"B"}')
  assert.equal(calls[1].init.body, '{"phone":"0901234567","phone_sharing_consent":true}')
  assert.equal(calls[2].url, 'http://localhost:8000/api/v1/me/roles')
  assert.equal(calls[2].init.method, 'POST')
  assert.equal(calls[2].init.body, '{"role":"landlord"}')
})

test('without an access token no request is sent and the caller gets a structured 401', async () => {
  const { calls, client } = api(() => ok(PROFILE))
  const account = createAccountApi(async () => null, client)
  for (const run of [() => account.getMe(), () => account.patchMe({ full_name: 'x' }), () => account.activateRole('tenant')]) {
    await assert.rejects(run(), (error: unknown) => isApiError(error) && error.status === 401 && error.code === 'AUTHENTICATION_REQUIRED')
  }
  assert.equal(calls.length, 0)
})

for (const [status, code] of [[401, 'AUTHENTICATION_REQUIRED'], [403, 'FORBIDDEN'], [422, 'VALIDATION_ERROR'], [503, 'DEPENDENCY_UNAVAILABLE']] as const) {
  test(`backend ${status} ${code} reaches the caller as a structured error with a safe message`, async () => {
    const { client } = api(() => new Response(JSON.stringify(envelope(code)), { status }))
    const account = createAccountApi(async () => 't.t.t', client)
    for (const run of [() => account.getMe(), () => account.patchMe({ phone: '0901234567' }), () => account.activateRole('landlord')]) {
      await assert.rejects(run(), (error: unknown) => {
        assert.ok(error instanceof ApiError)
        assert.equal(error.status, status)
        assert.equal(error.code, code)
        assert.equal(error.message.includes('SECRET'), false)
        return true
      })
    }
  })
}
