// MOCK_VERIFIED: fetch is mocked. These tests check request shapes and DTO validation of the client code, not a real backend.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createApiClient, isApiError } from '../../src/lib/api/client.ts'
import { createLandlordApi, parseListingPage, parseManagedListing, parseOwnerMediaPage, parseUploadedFile } from '../../src/lib/api/landlordApi.ts'

const L = '11111111-1111-4111-8111-111111111111'
const V = '22222222-2222-4222-8222-222222222222'
const M = '33333333-3333-4333-8333-333333333333'
const version = (over: Record<string, unknown> = {}) => ({
  id: V, version_number: 1, status: 'draft', title: 'Phòng A', description: 'Loại phòng: Phòng trọ\n\nmô tả', address_line: '1 Lê Lợi', province: 'Hà Nội',
  district: null, ward: null, latitude: null, longitude: null, rent_vnd: 2500000, deposit_vnd: null, area_m2: '25.00', availability: 'available',
  available_from: null, amenities: ['wifi'], rejection_reason: null, images: [{ id: M, media_id: M, display_order: 0, alt_text: null }], costs: [], ...over,
})
const listing = (over: Record<string, unknown> = {}) => ({ id: L, landlord_visibility: 'visible', current_public_version_id: null, admin_blocked: false, created_at: '2026-11-10T01:00:00Z', versions: [version()], versions_has_more: false, ...over })
const summary = (over: Record<string, unknown> = {}) => ({ id: L, landlord_visibility: 'visible', current_public_version_id: null, admin_blocked: false, created_at: '2026-11-10T01:00:00Z', title: 'Phòng A', latest_version_status: 'draft', ...over })
const uploaded = (over: Record<string, unknown> = {}) => ({ file_id: M, original_filename: 'a.jpg', detected_content_type: 'image/jpeg', size_bytes: 10, upload_status: 'ready', created_at: '2026-11-10T01:00:00Z', ...over })
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })
const draft = { title: 'A', address_line: 'B', province: 'C', rent_vnd: 1, area_m2: '25', availability: 'available' }

type Call = { url: string; init: RequestInit; headers: Headers }
function backend(respond: (call: Call) => Response, token: string | null = 'T.o.k') {
  const calls: Call[] = []
  const fetchImpl = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init, headers: new Headers(init.headers) }
    calls.push(call)
    return respond(call)
  }) as typeof fetch
  return { calls, api: createLandlordApi(async () => token, createApiClient({ baseUrl: 'http://localhost:8000', fetchImpl })) }
}
const kind = (k: string) => (e: unknown) => isApiError(e) && e.kind === k

test('listListings asks for one page with the Bearer token and never sends an owner', async () => {
  const { calls, api } = backend(() => json({ items: [summary()], limit: 20, offset: 0, has_more: true }))
  const page = await api.listListings(20, 0)
  assert.equal(page.hasMore, true)
  assert.equal(page.items[0].title, 'Phòng A')
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/landlord/listings?limit=20&offset=0')
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})

test('no token means no request and a structured 401', async () => {
  const { calls, api } = backend(() => json({}), null)
  await assert.rejects(api.listListings(20, 0), (e: unknown) => isApiError(e) && e.status === 401)
  assert.equal(calls.length, 0)
})

test('createListing POSTs the draft once; getListing/patch/createVersion/submit use the documented paths', async () => {
  const { calls, api } = backend((call) => json(listing(), call.url.endsWith('/landlord/listings') && call.init.method === 'POST' ? 201 : 200))
  assert.equal((await api.createListing(draft)).id, L)
  await api.getListing(L)
  await api.patchVersion(L, V, { title: 'B' })
  await api.createVersion(L, draft)
  await api.submitVersion(L, V)
  assert.deepEqual(calls.map((c) => `${c.init.method} ${c.url.replace('http://localhost:8000/api/v1', '')}`), [
    'POST /landlord/listings', `GET /landlord/listings/${L}`, `PATCH /landlord/listings/${L}/versions/${V}`,
    `POST /landlord/listings/${L}/versions`, `POST /landlord/listings/${L}/versions/${V}/submit`,
  ])
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), draft)
  assert.deepEqual(JSON.parse(String(calls[2].init.body)), { title: 'B' })
})

test('ids that are not UUIDs never reach the URL', async () => {
  const { calls, api } = backend(() => json(listing()))
  await assert.rejects(api.getListing('../x'), TypeError)
  await assert.rejects(api.patchVersion(L, 'x', {}), TypeError)
  await assert.rejects(api.showListing('../x'), TypeError)
  await assert.rejects(api.hideListing('../x'), TypeError)
  assert.equal(calls.length, 0)
})

test('show/hide POST the documented paths with the token and return the parsed listing', async () => {
  const { calls, api } = backend((call) => json(listing({ landlord_visibility: call.url.endsWith('/show') ? 'visible' : 'hidden' })))
  assert.equal((await api.showListing(L)).landlord_visibility, 'visible')
  assert.equal((await api.hideListing(L)).landlord_visibility, 'hidden')
  assert.deepEqual(calls.map((c) => `${c.init.method} ${c.url}`), [
    `POST http://localhost:8000/api/v1/landlord/listings/${L}/show`, `POST http://localhost:8000/api/v1/landlord/listings/${L}/hide`,
  ])
  for (const c of calls) {
    assert.equal(c.headers.get('Authorization'), 'Bearer T.o.k')
    assert.equal(c.init.body ?? null, null)
  }
})

test('show/hide without a token make no request and fail with 401', async () => {
  const { calls, api } = backend(() => json(listing()), null)
  await assert.rejects(api.showListing(L), (e: unknown) => isApiError(e) && e.status === 401)
  await assert.rejects(api.hideListing(L), (e: unknown) => isApiError(e) && e.status === 401)
  assert.equal(calls.length, 0)
})

test('uploadMedia sends exactly one multipart part named file', async () => {
  const { calls, api } = backend(() => json(uploaded(), 201))
  const file = new File([new Uint8Array([1, 2, 3])], 'a.jpg', { type: 'image/jpeg' })
  const result = await api.uploadMedia(L, file)
  assert.equal(result.file_id, M)
  const form = calls[0].init.body as FormData
  assert.deepEqual([...form.keys()], ['file'])
  assert.equal(calls[0].url, `http://localhost:8000/api/v1/landlord/listings/${L}/media`)
  assert.equal(calls[0].headers.get('Content-Type'), null, 'the browser sets the multipart boundary')
})

test('getMediaBlob fetches bytes with the token', async () => {
  const { calls, api } = backend(() => new Response(new Uint8Array([9]), { status: 200, headers: { 'Content-Type': 'image/png' } }))
  assert.equal((await api.getMediaBlob(L, M)).size, 1)
  assert.equal(calls[0].url, `http://localhost:8000/api/v1/landlord/listings/${L}/media/${M}/content`)
  assert.equal(calls[0].headers.get('Authorization'), 'Bearer T.o.k')
})

test('listMedia reads the owner media page', async () => {
  const { calls, api } = backend(() => json({ listing_id: L, items: [uploaded()], limit: 100, offset: 0, has_more: false }))
  assert.equal((await api.listMedia(L)).items.length, 1)
  assert.ok(calls[0].url.endsWith(`/media?limit=100&offset=0`))
})

test('HTTP failures keep status and code (403, 404, 409, 413, 415, 422, 429 with Retry-After, 503 feature flag)', async () => {
  for (const [status, code] of [[403, 'FORBIDDEN'], [404, 'RESOURCE_NOT_ACCESSIBLE'], [409, 'INVALID_STATE'], [413, 'FILE_TOO_LARGE'], [415, 'UNSUPPORTED_MEDIA_TYPE'], [422, 'VALIDATION_ERROR'], [503, 'FEATURE_NOT_ENABLED']] as const) {
    const { api } = backend(() => json({ error: { code, message: 'SECRET' } }, status))
    await assert.rejects(api.getListing(L), (e: unknown) => isApiError(e) && e.status === status && e.code === code && !e.message.includes('SECRET'))
  }
  const { api } = backend(() => json({ error: { code: 'RATE_LIMIT_EXCEEDED', message: 'x' } }, 429, { 'Retry-After': '7' }))
  await assert.rejects(api.uploadMedia(L, new File([new Uint8Array([1])], 'a.png', { type: 'image/png' })), (e: unknown) => isApiError(e) && e.status === 429 && e.retryAfterSeconds === 7)
})

test('network failure is a network error', async () => {
  const client = createApiClient({ fetchImpl: (async () => { throw new TypeError('offline') }) as typeof fetch })
  await assert.rejects(createLandlordApi(async () => 'a.b.c', client).getListing(L), kind('network'))
})

test('parsers accept the documented DTOs (area as decimal string, nullable fields)', () => {
  const parsed = parseManagedListing(listing())
  assert.equal(parsed.versions[0].area_m2, '25.00')
  assert.equal(parsed.versions[0].images[0].media_id, M)
  assert.equal(parseManagedListing(listing({ versions: [version({ area_m2: 25.5 })] })).versions[0].area_m2, '25.5')
  assert.equal(parseListingPage({ items: [summary({ title: null, latest_version_status: null })], limit: 20, offset: 0, has_more: false }).items[0].title, null)
  assert.equal(parseUploadedFile(uploaded()).upload_status, 'ready')
  assert.equal(parseOwnerMediaPage({ listing_id: L, items: [], limit: 1, offset: 0, has_more: false }).items.length, 0)
})

test('malformed responses are invalid_response errors, never guessed defaults', () => {
  const bad = kind('invalid_response')
  assert.throws(() => parseManagedListing(null), bad)
  assert.throws(() => parseManagedListing(listing({ id: 'nope' })), bad)
  assert.throws(() => parseManagedListing(listing({ versions: 'x' })), bad)
  assert.throws(() => parseManagedListing(listing({ versions: [version({ status: 'published' })] })), bad)
  assert.throws(() => parseManagedListing(listing({ versions: [version({ rent_vnd: '1' })] })), bad)
  assert.throws(() => parseManagedListing(listing({ versions: [version({ amenities: [1] })] })), bad)
  assert.throws(() => parseManagedListing(listing({ versions: [version({ images: [{ id: M, display_order: 'a' }] })] })), bad)
  assert.throws(() => parseManagedListing(listing({ admin_blocked: 'no' })), bad)
  assert.throws(() => parseListingPage({ items: [summary({ latest_version_status: 'live' })], limit: 1, offset: 0, has_more: false }), bad)
  assert.throws(() => parseListingPage({ items: [], limit: 1, offset: 0 }), bad)
  assert.throws(() => parseUploadedFile(uploaded({ upload_status: 'pending' })), bad)
  assert.throws(() => parseUploadedFile(uploaded({ detected_content_type: 'application/pdf' })), bad)
  assert.throws(() => parseOwnerMediaPage({ listing_id: L, items: [{}], limit: 1, offset: 0, has_more: false }), bad)
})

test('a parser failure surfaces through the API call', async () => {
  const { api } = backend(() => json({ nope: true }))
  await assert.rejects(api.getListing(L), kind('invalid_response'))
})
