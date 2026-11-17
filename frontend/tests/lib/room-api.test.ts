// MOCK_VERIFIED: SafeRoom transport (public rooms, room detail, public image list, contact) against a stubbed fetch.
import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { fetchRoom, fetchRoomContact, fetchRoomImages, fetchRoomPage, isListingId, parseRoom } from '../../src/features/safe-room/roomApi.ts'
import { isApiError } from '../../src/lib/api/client.ts'

const original = globalThis.fetch
afterEach(() => { globalThis.fetch = original })

type Call = { url: string; init: RequestInit }
function stubFetch(respond: (call: Call, index: number) => Response | Promise<Response>) {
  const calls: Call[] = []
  globalThis.fetch = (async (input: string | URL | Request, init: RequestInit = {}) => {
    const call = { url: String(input), init }
    calls.push(call)
    return respond(call, calls.length - 1)
  }) as typeof fetch
  return calls
}

const ID = '11111111-1111-4111-8111-111111111111'
const IMG = '22222222-2222-4222-8222-222222222222'
const room = (over: Record<string, unknown> = {}) => ({
  listing_id: ID, title: 'Phòng mẫu', description: 'Mô tả', province: 'Đà Nẵng', district: null, rent_vnd: 2_000_000,
  deposit_vnd: null, area_m2: '20.00', availability: 'available', available_from: null, amenities: ['Wi-Fi'], published_at: '2026-11-01T00:00:00Z',
  images: [{ display_order: 0, alt_text: null }],
  costs: [{ cost_type: 'electricity', disclosure_status: 'specified', amount_vnd: 3500, billing_period: 'kWh', notes: null }],
  ...over,
})
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })
const envelope = (code: string) => ({ error: { code, message: 'SECRET server text', request_id: 'r' } })
const signal = () => new AbortController().signal
const invalid = (error: unknown) => isApiError(error) && error.kind === 'invalid_response'
const token = async () => 'tok'

test('room page: documented URL, anonymous, one request per page', async () => {
  const calls = stubFetch(() => json({ items: [room()], limit: 20, offset: 40, has_more: true }))
  const page = await fetchRoomPage('rent_asc', { province: 'Đà Nẵng', min_rent_vnd: 1_000_000, max_area_m2: undefined }, 40, 20, signal())
  assert.equal(page.items.length, 1)
  assert.equal(page.has_more, true)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/api/v1/rooms?limit=20&offset=40&sort=rent_asc&province=%C4%90%C3%A0+N%E1%BA%B5ng&min_rent_vnd=1000000')
  const headers = new Headers(calls[0].init.headers)
  assert.equal(headers.has('Authorization'), false)
  assert.equal(calls[0].init.credentials, 'omit')
})

test('room page: a wrong shape is an invalid_response error, never guessed data', async () => {
  for (const body of [null, [], { items: [{ nope: 1 }], limit: 20, offset: 0, has_more: false }, { items: [room()], limit: 20, offset: 0 }, { items: [room()], has_more: 'no', limit: 20, offset: 0 }]) {
    stubFetch(() => json(body))
    await assert.rejects(fetchRoomPage('newest', {}, 0, 20, signal()), invalid, JSON.stringify(body))
  }
})

test('room parser rejects every field of the wrong type', () => {
  assert.equal(parseRoom(room()).listing_id, ID)
  const bad: Array<Record<string, unknown>> = [
    { listing_id: 'abc' }, { listing_id: `${ID}/../x` }, { title: 5 }, { description: null }, { province: 1 }, { district: 3 },
    { rent_vnd: '2000000' }, { rent_vnd: -1 }, { rent_vnd: 1.5 }, { deposit_vnd: 'x' }, { area_m2: 20 }, { area_m2: 'abc' }, { availability: null },
    { available_from: 5 }, { amenities: 'Wi-Fi' }, { amenities: [1] }, { published_at: 1 }, { images: [{ display_order: -1, alt_text: null }] },
    { images: [{ display_order: 0, alt_text: 4 }] }, { images: null }, { costs: [{ cost_type: 'x', disclosure_status: 'maybe', amount_vnd: null, billing_period: null, notes: null }] },
    { costs: [{ cost_type: 'x', disclosure_status: 'specified', amount_vnd: '1', billing_period: null, notes: null }] },
  ]
  for (const over of bad) assert.throws(() => parseRoom(room(over)), invalid, JSON.stringify(over))
  assert.throws(() => parseRoom('x'), invalid)
})

test('room detail: path carries the validated id; 404 stays a structured http error', async () => {
  const calls = stubFetch(() => json(room()))
  assert.equal((await fetchRoom(ID, signal())).title, 'Phòng mẫu')
  assert.equal(calls[0].url, `/api/v1/rooms/${ID}`)
  assert.equal(new Headers(calls[0].init.headers).has('Authorization'), false)

  stubFetch(() => json(envelope('RESOURCE_NOT_ACCESSIBLE'), 404))
  await assert.rejects(fetchRoom(ID, signal()), (error: unknown) => isApiError(error) && error.status === 404 && !error.message.includes('SECRET'))

  stubFetch(() => json(room({ listing_id: '33333333-3333-4333-8333-333333333333' })))
  await assert.rejects(fetchRoom(ID, signal()), invalid, 'a room with another id is not accepted')
})

test('an id that is not a UUID never reaches the network (treated as not found)', async () => {
  assert.equal(isListingId(ID), true)
  for (const id of ['', 'abc', '../me', `${ID}/contact`, `${ID}?x=1`, ' ' + ID, '%2e%2e']) {
    assert.equal(isListingId(id), false, id)
    const calls = stubFetch(() => json(room()))
    const notFound = (error: unknown) => isApiError(error) && error.status === 404
    await assert.rejects(fetchRoom(id, signal()), notFound)
    await assert.rejects(fetchRoomImages(id, signal()), notFound)
    await assert.rejects(fetchRoomContact(id, token, signal()), notFound)
    assert.equal(calls.length, 0, id)
  }
})

test('image list: parsed strictly; 503 FEATURE_NOT_ENABLED is kept for the caller', async () => {
  const item = { image_id: IMG, display_order: 0, alt_text: null, content_url: `/api/v1/rooms/${ID}/images/${IMG}/content` }
  const calls = stubFetch(() => json({ listing_id: ID, items: [item] }))
  assert.deepEqual(await fetchRoomImages(ID, signal()), [item])
  assert.equal(calls[0].url, `/api/v1/rooms/${ID}/images`)
  assert.equal(new Headers(calls[0].init.headers).has('Authorization'), false)

  for (const body of [{ listing_id: ID }, { listing_id: '33333333-3333-4333-8333-333333333333', items: [] }, { listing_id: ID, items: [{ ...item, image_id: 'x' }] }, { listing_id: ID, items: [{ ...item, content_url: 5 }] }, { listing_id: ID, items: [{ ...item, display_order: '0' }] }]) {
    stubFetch(() => json(body))
    await assert.rejects(fetchRoomImages(ID, signal()), invalid, JSON.stringify(body))
  }
  stubFetch(() => json(envelope('FEATURE_NOT_ENABLED'), 503))
  await assert.rejects(fetchRoomImages(ID, signal()), (error: unknown) => isApiError(error) && error.status === 503 && error.code === 'FEATURE_NOT_ENABLED')
})

test('contact: sends the caller token, validates the phone, keeps 404/429 (Retry-After) structured', async () => {
  const calls = stubFetch(() => json({ listing_id: ID, phone: '+84901234567' }))
  assert.deepEqual(await fetchRoomContact(ID, token, signal()), { listing_id: ID, phone: '+84901234567' })
  assert.equal(calls[0].url, `/api/v1/rooms/${ID}/contact`)
  assert.equal(new Headers(calls[0].init.headers).get('Authorization'), 'Bearer tok')

  for (const body of [{ listing_id: ID }, { listing_id: ID, phone: 'javascript:alert(1)' }, { listing_id: ID, phone: '0901 234 567' }, { listing_id: '33333333-3333-4333-8333-333333333333', phone: '0901234567' }]) {
    stubFetch(() => json(body))
    await assert.rejects(fetchRoomContact(ID, token, signal()), invalid, JSON.stringify(body))
  }
  stubFetch(() => json(envelope('RATE_LIMIT_EXCEEDED'), 429, { 'Retry-After': '90' }))
  await assert.rejects(fetchRoomContact(ID, token, signal()), (error: unknown) => isApiError(error) && error.status === 429 && error.retryAfterSeconds === 90)
})

test('contact: no token means no request (same structured 401 as the backend)', async () => {
  const calls = stubFetch(() => json({ listing_id: ID, phone: '0901234567' }))
  await assert.rejects(fetchRoomContact(ID, async () => null, signal()), (error: unknown) => isApiError(error) && error.status === 401)
  assert.equal(calls.length, 0)
})

test('cancellation: an aborted request rethrows the original abort error', async () => {
  const controller = new AbortController()
  const abortError = new DOMException('aborted', 'AbortError')
  stubFetch(() => { controller.abort(); throw abortError })
  await assert.rejects(fetchRoomPage('newest', {}, 0, 20, controller.signal), (error: unknown) => error === abortError)
})
