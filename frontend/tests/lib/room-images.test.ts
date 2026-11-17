// Pure image logic of the tenant marketplace: URL safety, ordering, the request scheduler and the honest fallback texts.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ApiError } from '../../src/lib/api/client.ts'
import { createImageLoader, imageNote, resolveImageUrl, usableImages } from '../../src/features/safe-room/roomImages.ts'
import type { PublicImageItem } from '../../src/features/safe-room/types.ts'

const L = '11111111-1111-4111-8111-111111111111'
const OTHER = '33333333-3333-4333-8333-333333333333'
const I1 = '22222222-2222-4222-8222-222222222221'
const I2 = '22222222-2222-4222-8222-222222222222'
const path = (listing: string, image: string) => `/api/v1/rooms/${listing}/images/${image}/content`
const item = (image: string, order: number, over: Partial<PublicImageItem> = {}): PublicImageItem => ({ image_id: image, display_order: order, alt_text: null, content_url: path(L, image), ...over })
const listingId = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`

test('resolveImageUrl accepts only the exact backend path of this listing and image', () => {
  assert.equal(resolveImageUrl(L, item(I1, 0), 'https://api.example'), `https://api.example${path(L, I1)}`)
  assert.equal(resolveImageUrl(L, item(I1, 0), ''), path(L, I1), 'empty base = same origin')
})

test('resolveImageUrl rejects hostile or unexpected content_url values', () => {
  const good = path(L, I1)
  const hostile = [
    'https://evil.example/x.png', `https://evil.example${good}`, `//evil.example${good}`, path(OTHER, I1), path(L, I2), `${good}/extra`, `${good}?x=1`, `${good}#f`,
    'javascript:alert(1)', `\\\\evil.example${good}`, good.replaceAll('/', '\\'), good.replace('/images/', '%2Fimages%2F'), `/api/v1/rooms/${L}/../${L}/images/${I1}/content`,
    `/api/v1/rooms/${L}/images/..%2f${I1}/content`, ` ${good}`, `${good} `, good.toUpperCase(), '', 'data:image/png;base64,AAAA', `/api/v1/rooms/${L}/images/${I1}/content/`,
  ]
  for (const content_url of hostile) assert.equal(resolveImageUrl(L, item(I1, 0, { content_url }), 'https://api.example'), null, content_url)
  assert.equal(resolveImageUrl('not-a-uuid', { image_id: I1, content_url: `/api/v1/rooms/not-a-uuid/images/${I1}/content` }, ''), null)
  assert.equal(resolveImageUrl(L, { image_id: '../x', content_url: `/api/v1/rooms/${L}/images/../x/content` }, ''), null)
})

test('usableImages orders by display_order and drops entries whose URL is not accepted', () => {
  const images = usableImages(L, [item(I2, 1, { alt_text: 'Bếp' }), item(I1, 0), item(OTHER, 2, { content_url: 'https://evil.example/x.png' })], '')
  assert.deepEqual(images, [{ id: I1, url: path(L, I1), alt: null }, { id: I2, url: path(L, I2), alt: 'Bếp' }])
})

test('loader: at most 3 requests at once, one request per listing, successes cached', async () => {
  let active = 0, peak = 0
  const calls: string[] = []
  const gates: Array<() => void> = []
  const loader = createImageLoader(async (id) => {
    calls.push(id)
    active += 1
    peak = Math.max(peak, active)
    await new Promise<void>((resolve) => gates.push(resolve))
    active -= 1
    return [item(I1, 0, { content_url: path(id, I1) })]
  }, '')
  const ids = Array.from({ length: 8 }, (_unused, n) => listingId(n))
  const all = ids.map((id) => loader.load(id))
  assert.equal(loader.load(ids[0]), all[0], 'same listing shares one promise')
  for (let turn = 0; turn < 8; turn += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0))
    assert.ok(active <= 3, `active ${active}`)
    gates.shift()?.()
  }
  const results = await Promise.all(all)
  assert.equal(peak, 3)
  assert.equal(calls.length, 8)
  assert.ok(results.every((result) => result.status === 'ready' && result.images.length === 1))
  await loader.load(ids[3])
  assert.equal(calls.length, 8, 'a loaded listing is not requested again')
})

test('loader: an error is reported and not cached; 503 FEATURE_NOT_ENABLED stops further requests', async () => {
  let fail: unknown = new ApiError({ kind: 'network', status: 0, code: 'NETWORK_ERROR' })
  let calls = 0
  const loader = createImageLoader(async () => { calls += 1; if (fail) throw fail; return [] }, '')
  assert.deepEqual(await loader.load(L), { status: 'error' })
  fail = null
  assert.deepEqual(await loader.load(L), { status: 'ready', listed: 0, images: [] }, 'retried after a failure')
  assert.equal(calls, 2)

  fail = new ApiError({ kind: 'http', status: 503, code: 'FEATURE_NOT_ENABLED' })
  assert.deepEqual(await loader.load(OTHER), { status: 'disabled' })
  assert.deepEqual(await loader.load(listingId(9)), { status: 'disabled' })
  assert.equal(calls, 3, 'no request after the server said the feature is off')
})

test('loader: cancelPending aborts what is in flight or queued; a later load requests again', async () => {
  const signals: AbortSignal[] = []
  let answer = false
  const loader = createImageLoader((_id, signal) => new Promise<PublicImageItem[]>((resolve, reject) => {
    signals.push(signal)
    if (answer) resolve([])
    else signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
  }), '')
  const pending = [0, 1, 2, 3, 4].map((n) => loader.load(listingId(n)))
  await new Promise((resolve) => setTimeout(resolve, 0))
  assert.equal(signals.length, 3)
  loader.cancelPending()
  assert.ok((await Promise.all(pending)).every((result) => result.status === 'aborted'))
  assert.equal(signals.length, 3, 'queued requests never started')
  answer = true
  assert.equal((await loader.load(listingId(0))).status, 'ready')
})

test('imageNote: one honest text per state', () => {
  assert.equal(imageNote(0, null), 'Chưa có ảnh phòng')
  assert.equal(imageNote(2, null), null, 'loading: skeleton, no text')
  assert.equal(imageNote(2, { status: 'aborted' }), null)
  assert.equal(imageNote(2, { status: 'disabled' }), 'Ảnh phòng chưa được bật trên máy chủ')
  assert.equal(imageNote(2, { status: 'error' }), 'Không tải được ảnh')
  assert.equal(imageNote(2, { status: 'ready', listed: 0, images: [] }), 'Ảnh chưa xem được')
  assert.equal(imageNote(2, { status: 'ready', listed: 1, images: [] }), 'Không tải được ảnh', 'listed but no acceptable URL')
  assert.equal(imageNote(2, { status: 'ready', listed: 1, images: [{ id: I1, url: path(L, I1), alt: null }] }), null)
})

test('loader: a cached list is dropped when the room now has a different number of photos, or after the time limit', async () => {
  let photos = 2
  let calls = 0
  let clock = 1_000
  const loader = createImageLoader(async (id) => {
    calls += 1
    return Array.from({ length: photos }, (_, n) => ({ image_id: `00000000-0000-4000-8000-00000000000${n + 1}`, display_order: n, alt_text: null, content_url: `/api/v1/rooms/${id}/images/00000000-0000-4000-8000-00000000000${n + 1}/content` }))
  }, '', 3, () => clock, 60_000)
  assert.equal((await loader.load(L, 2) as { listed: number }).listed, 2)
  assert.equal((await loader.load(L, 2) as { listed: number }).listed, 2)
  assert.equal(calls, 1, 'same photo count and fresh: served from the cache')
  photos = 3 // the landlord added a photo; the room detail now reports 3
  assert.equal((await loader.load(L, 3) as { listed: number }).listed, 3)
  assert.equal(calls, 2, 'a different photo count asks again')
  clock += 61_000 // a replaced photo keeps the count: the time limit covers it
  await loader.load(L, 3)
  assert.equal(calls, 3, 'an old list is asked again')
  await loader.load(L)
  assert.equal(calls, 3, 'no expected count: the fresh cached list is used')
})
