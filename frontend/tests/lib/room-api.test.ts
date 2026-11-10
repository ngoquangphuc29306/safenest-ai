// SafeRoom transport after the migration to the shared API client: same URLs, same messages, still anonymous.
import assert from 'node:assert/strict'
import { afterEach, test } from 'node:test'
import { fetchPublicRooms } from '../../src/features/safe-room/roomApi.ts'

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

const room = (id: string) => ({
  listing_id: id, title: 'Phòng mẫu', description: 'Mô tả', province: 'Đà Nẵng', district: null, rent_vnd: 2_000_000,
  deposit_vnd: null, area_m2: '20.0', availability: 'available', available_from: null, amenities: [], published_at: '2026-11-01T00:00:00Z', images: [], costs: [],
})
const page = (ids: string[], hasMore: boolean) => new Response(JSON.stringify({ items: ids.map(room), limit: 100, offset: 0, has_more: hasMore }), { status: 200 })
const signal = () => new AbortController().signal

test('requests the documented URL anonymously (no Authorization, no cookies)', async () => {
  const calls = stubFetch(() => page(['a'], false))
  const rooms = await fetchPublicRooms('rent_asc', { province: 'Đà Nẵng', min_rent_vnd: 1_000_000, max_area_m2: undefined }, signal())
  assert.equal(rooms.length, 1)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/api/v1/rooms?limit=100&offset=0&sort=rent_asc&province=%C4%90%C3%A0+N%E1%BA%B5ng&min_rent_vnd=1000000')
  const headers = new Headers(calls[0].init.headers)
  assert.equal(headers.has('Authorization'), false)
  assert.equal(headers.get('Accept'), 'application/json')
  assert.equal(calls[0].init.credentials, 'omit')
})

test('keeps the offset-pagination semantics (next offset while has_more)', async () => {
  const calls = stubFetch((_call, index) => page([`r${index}`], index < 2))
  const rooms = await fetchPublicRooms('newest', {}, signal())
  assert.deepEqual(rooms.map((item) => item.listing_id), ['r0', 'r1', 'r2'])
  assert.deepEqual(calls.map((call) => new URL(call.url, 'http://x').searchParams.get('offset')), ['0', '100', '200'])
})

test('keeps the 101-page safety limit', async () => {
  const calls = stubFetch(() => page(['x'], true))
  await assert.rejects(fetchPublicRooms('newest', {}, signal()), { message: 'Danh sách vượt quá giới hạn phân trang hiện tại.' })
  assert.equal(calls.length, 101)
})

test('keeps the user-facing error messages', async () => {
  stubFetch(() => new Response('{"error":{"code":"RESOURCE_NOT_ACCESSIBLE","message":"x","request_id":"r"}}', { status: 404 }))
  await assert.rejects(fetchPublicRooms('newest', {}, signal()), { message: 'Không thể tải danh sách phòng (HTTP 404).' })

  stubFetch(() => { throw new TypeError('fetch failed') })
  await assert.rejects(fetchPublicRooms('newest', {}, signal()), { message: 'Không thể kết nối tới máy chủ SafeNest.' })

  stubFetch(() => new Response('{broken', { status: 200 }))
  await assert.rejects(fetchPublicRooms('newest', {}, signal()), { message: 'Dữ liệu danh sách phòng không đúng định dạng API.' })

  stubFetch(() => new Response(JSON.stringify({ items: [{ nope: 1 }], has_more: false }), { status: 200 }))
  await assert.rejects(fetchPublicRooms('newest', {}, signal()), { message: 'Dữ liệu danh sách phòng không đúng định dạng API.' })
})

test('keeps cancellation: an aborted request rethrows the original abort error', async () => {
  const controller = new AbortController()
  const abortError = new DOMException('aborted', 'AbortError')
  stubFetch(() => { controller.abort(); throw abortError })
  await assert.rejects(fetchPublicRooms('newest', {}, controller.signal), (error: unknown) => error === abortError)
})
