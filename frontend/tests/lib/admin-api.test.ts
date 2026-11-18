// MOCK_VERIFIED: fetch is mocked. These tests check request shapes and DTO validation of the client code, not a real backend.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createApiClient, isApiError } from '../../src/lib/api/client.ts'
import { createAdminApi } from '../../src/lib/api/adminApi.ts'

const L = '11111111-1111-4111-8111-111111111111'
const V = '22222222-2222-4222-8222-222222222222'
const M = '33333333-3333-4333-8333-333333333333'
const BASE = 'http://localhost:8000/api/v1/admin/listing-versions'
const item = (over: Record<string, unknown> = {}) => ({ id: V, listing_id: L, version_number: 2, status: 'pending_review', title: 'Phòng A', submitted_at: '2026-11-10T01:00:00Z', ...over })
const version = () => ({
  id: V, version_number: 1, status: 'pending_review', title: 'Phòng A', description: 'd', address_line: '1 Lê Lợi', province: 'Hà Nội',
  district: null, ward: null, latitude: null, longitude: null, rent_vnd: 2500000, deposit_vnd: null, area_m2: '25.00', availability: 'available',
  available_from: null, amenities: [], rejection_reason: null, images: [{ id: M, media_id: M, display_order: 0, alt_text: null }], costs: [],
})
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

type Call = { url: string; init: RequestInit; headers: Headers }
function backend(respond: (call: Call) => Response, token: string | null = 'T.o.k') {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, api: createAdminApi(async () => token, createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })) }
}

test('listPendingVersions requests the pending queue page with the Bearer token', async () => {
  const { calls, api } = backend(() => json({ items: [item()], limit: 20, offset: 40, has_more: true }))
  const page = await api.listPendingVersions(40)
  assert.equal(page.hasMore, true)
  assert.equal(page.items[0].title, 'Phòng A')
  assert.equal(calls[0].init.method, 'GET')
  assert.equal(calls[0].url, `${BASE}?status=pending_review&limit=20&offset=40`)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})

test('queue parser rejects malformed items', async () => {
  for (const bad of [item({ id: 'x' }), item({ listing_id: 1 }), item({ version_number: 1.5 }), item({ title: null }), item({ submitted_at: 5 }), 'nope']) {
    const { api } = backend(() => json({ items: [bad], has_more: false }))
    await assert.rejects(api.listPendingVersions(0), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
  }
  const { api } = backend(() => json({ items: [], has_more: 'yes' }))
  await assert.rejects(api.listPendingVersions(0), (e: unknown) => isApiError(e) && e.kind === 'invalid_response')
  const ok = backend(() => json({ items: [item({ submitted_at: null })], has_more: false }))
  assert.equal((await ok.api.listPendingVersions(0)).items[0].submitted_at, null)
})

test('getVersion GETs the detail and parses it', async () => {
  const { calls, api } = backend(() => json(version()))
  assert.equal((await api.getVersion(V)).id, V)
  assert.equal(`${calls[0].init.method} ${calls[0].url}`, `GET ${BASE}/${V}`)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})

test('no token means no request and a structured 401', async () => {
  const { calls, api } = backend(() => json({}), null)
  await assert.rejects(api.listPendingVersions(0), (e: unknown) => isApiError(e) && e.status === 401)
  await assert.rejects(api.getVersion(V), (e: unknown) => isApiError(e) && e.status === 401)
  await assert.rejects(api.moderate(V, 'approved', null), (e: unknown) => isApiError(e) && e.status === 401)
  await assert.rejects(api.getVersionImageBlob(V, M), (e: unknown) => isApiError(e) && e.status === 401)
  assert.equal(calls.length, 0)
})

test('ids that are not UUIDs never reach the URL', async () => {
  const { calls, api } = backend(() => json(version()))
  await assert.rejects(api.getVersion('../x'), TypeError)
  await assert.rejects(api.moderate('../x', 'approved', null), TypeError)
  await assert.rejects(api.getVersionImageBlob('../x', M), TypeError)
  await assert.rejects(api.getVersionImageBlob(V, '../x'), TypeError)
  assert.equal(calls.length, 0)
})

test('approve sends exactly {"decision":"approved"} to the moderation route and accepts 204', async () => {
  const { calls, api } = backend(() => new Response(null, { status: 204 }))
  await api.moderate(V, 'approved', null)
  assert.equal(`${calls[0].init.method} ${calls[0].url}`, `POST ${BASE}/${V}/moderation`)
  assert.equal(calls[0].init.body, '{"decision":"approved"}')
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})

test('reject / needs_more_info send the trimmed reason; 200 characters are accepted', async () => {
  const { calls, api } = backend(() => new Response(null, { status: 204 }))
  await api.moderate(V, 'rejected', '  Ảnh mờ  ')
  await api.moderate(V, 'needs_more_info', 'a'.repeat(200))
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), { decision: 'rejected', reason: 'Ảnh mờ' })
  assert.deepEqual(JSON.parse(String(calls[1].init.body)), { decision: 'needs_more_info', reason: 'a'.repeat(200) })
})

test('a missing, blank or over-long reason throws TypeError before any request', async () => {
  const { calls, api } = backend(() => new Response(null, { status: 204 }))
  for (const decision of ['rejected', 'needs_more_info'] as const) {
    for (const reason of [null, '', '   ', 'a'.repeat(201)]) {
      await assert.rejects(api.moderate(V, decision, reason), TypeError)
    }
  }
  assert.equal(calls.length, 0)
})

test('409, 403 and 422 keep status and code', async () => {
  for (const [status, code] of [[409, 'LISTING_VERSION_STATE_CONFLICT'], [403, 'FORBIDDEN'], [422, 'VALIDATION_ERROR']] as const) {
    const { api } = backend(() => json({ error: { code, message: 'm' } }, status))
    await assert.rejects(api.moderate(V, 'approved', null), (e: unknown) => isApiError(e) && e.status === status && e.code === code)
  }
})

test('the image blob is fetched from the admin content route with the token', async () => {
  const { calls, api } = backend(() => new Response(new Blob(['abc'], { type: 'image/png' }), { status: 200 }))
  const blob = await api.getVersionImageBlob(V, M)
  assert.equal(await blob.text(), 'abc')
  assert.equal(`${calls[0].init.method} ${calls[0].url}`, `GET ${BASE}/${V}/images/${M}/content`)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})
