// Upload queue state machine (D6). No network: `upload` is a stub.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { MAX_IMAGES, MAX_IMAGE_BYTES, addFiles, attachmentsOf, checkFile, removeItem, retryFailed, runUploads, type QueueItem } from '../../src/features/landlord/imageUploads.ts'
import { ApiError } from '../../src/lib/api/client.ts'
import { uploadFailure } from '../../src/features/landlord/landlordErrors.ts'

let n = 0
const newId = () => `i${(n += 1)}`
const file = (name: string, type = 'image/jpeg', size = 100) => ({ name, type, size, file: new Blob([new Uint8Array(1)]) })

function harness(items: QueueItem[]) {
  let state = items
  return {
    get: () => state,
    update: (id: string, patch: Partial<QueueItem>) => { state = state.map((i) => (i.id === id ? { ...i, ...patch } : i)) },
    state: () => state,
  }
}

test('type, size and emptiness are checked before anything is queued', () => {
  assert.equal(checkFile({ name: 'a.jpg', type: 'image/jpeg', size: MAX_IMAGE_BYTES }), null)
  assert.match(checkFile({ name: 'a.gif', type: 'image/gif', size: 1 }) ?? '', /JPEG hoặc PNG/)
  assert.match(checkFile({ name: 'a.webp', type: 'image/webp', size: 1 }) ?? '', /JPEG hoặc PNG/)
  assert.match(checkFile({ name: 'a.png', type: 'image/png', size: MAX_IMAGE_BYTES + 1 }) ?? '', /5 MB/)
  assert.match(checkFile({ name: 'a.png', type: 'image/png', size: 0 }) ?? '', /trống/)
})

test('addFiles queues valid files, reports bad ones and stops at the cap of 10', () => {
  const { items, rejected } = addFiles([], [file('a.jpg'), file('b.gif', 'image/gif'), file('c.png', 'image/png')], newId)
  assert.deepEqual(items.map((i) => [i.name, i.status]), [['a.jpg', 'pending'], ['c.png', 'pending']])
  assert.equal(rejected.length, 1)
  const full = addFiles([], Array.from({ length: 12 }, (_, i) => file(`${i}.jpg`)), newId)
  assert.equal(full.items.length, MAX_IMAGES)
  assert.match(full.rejected.join(' '), /tối đa 10/)
  assert.equal(addFiles(full.items, [file('x.jpg')], newId).items.length, MAX_IMAGES)
})

test('uploads run one at a time, in order, and the results are attached by position', async () => {
  const h = harness(addFiles([], [file('a.jpg'), file('b.jpg'), file('c.jpg')], newId).items)
  let running = 0
  let peak = 0
  const order: string[] = []
  const result = await runUploads({
    get: h.get, update: h.update, isStale: () => false, describe: uploadFailure,
    upload: async (item) => { running += 1; peak = Math.max(peak, running); order.push(item.name); await Promise.resolve(); running -= 1; return `m-${item.name}` },
  })
  assert.equal(result.uploaded, 3)
  assert.equal(peak, 1)
  assert.deepEqual(order, ['a.jpg', 'b.jpg', 'c.jpg'])
  assert.deepEqual(attachmentsOf(h.state()), [0, 1, 2].map((i) => ({ media_id: `m-${['a', 'b', 'c'][i]}.jpg`, display_order: i, alt_text: null })))
  assert.ok(h.state().every((i) => i.file === null), 'bytes are released after upload')
})

test('a failed file does not block the others, and a retry uploads only the failed one', async () => {
  const h = harness(addFiles([], [file('a.jpg'), file('b.jpg'), file('c.jpg')], newId).items)
  const uploads: string[] = []
  let failB = true
  const upload = async (item: QueueItem) => {
    uploads.push(item.name)
    if (item.name === 'b.jpg' && failB) throw new ApiError({ kind: 'http', status: 422, code: 'VALIDATION_ERROR' })
    return `m-${item.name}`
  }
  await runUploads({ get: h.get, update: h.update, isStale: () => false, describe: uploadFailure, upload })
  assert.deepEqual(h.state().map((i) => i.status), ['uploaded', 'failed', 'uploaded'])
  assert.ok(h.state()[1].error)
  failB = false
  uploads.length = 0
  h.update('x', {}) // no-op
  const retried = retryFailed(h.state())
  assert.deepEqual(retried.map((i) => i.status), ['uploaded', 'pending', 'uploaded'])
  const h2 = harness(retried)
  await runUploads({ get: h2.get, update: h2.update, isStale: () => false, describe: uploadFailure, upload })
  assert.deepEqual(uploads, ['b.jpg'])
  assert.deepEqual(h2.state().map((i) => i.status), ['uploaded', 'uploaded', 'uploaded'])
})

test('a busy server (429) stops the queue and leaves the rest pending; a disabled feature is reported', async () => {
  const h = harness(addFiles([], [file('a.jpg'), file('b.jpg')], newId).items)
  const result = await runUploads({ get: h.get, update: h.update, isStale: () => false, describe: uploadFailure,
    upload: async () => { throw new ApiError({ kind: 'http', status: 429, code: 'RATE_LIMIT_EXCEEDED', retryAfterSeconds: 4 }) } })
  assert.equal(result.stopped, true)
  assert.deepEqual(h.state().map((i) => i.status), ['failed', 'pending'])
  assert.match(h.state()[0].error ?? '', /4 giây/)
  const g = harness(addFiles([], [file('a.jpg')], newId).items)
  const off = await runUploads({ get: g.get, update: g.update, isStale: () => false, describe: uploadFailure,
    upload: async () => { throw new ApiError({ kind: 'http', status: 503, code: 'FEATURE_NOT_ENABLED' }) } })
  assert.equal(off.featureDisabled, true)
})

test('results that arrive after the listing or user changed are dropped', async () => {
  const h = harness(addFiles([], [file('a.jpg'), file('b.jpg')], newId).items)
  let stale = false
  const result = await runUploads({ get: h.get, update: h.update, describe: uploadFailure, isStale: () => stale,
    upload: async () => { stale = true; return 'm' } })
  assert.equal(result.uploaded, 0)
  assert.deepEqual(h.state().map((i) => i.status), ['uploading', 'pending'], 'nothing was reported after the change')
  const g = harness(addFiles([], [file('a.jpg')], newId).items)
  stale = false
  await runUploads({ get: g.get, update: g.update, describe: uploadFailure, isStale: () => stale,
    upload: async () => { stale = true; throw new Error('late') } })
  assert.equal(g.state()[0].status, 'uploading')
})

test('removing an image drops it from the attachments; persisted images have no file', () => {
  const items: QueueItem[] = [
    { id: 'p1', name: 'x', status: 'uploaded', file: null, mediaId: 'm1', error: null },
    { id: 'p2', name: 'y', status: 'uploaded', file: null, mediaId: 'm2', error: null },
    { id: 'p3', name: 'z', status: 'failed', file: null, mediaId: null, error: 'e' },
  ]
  assert.deepEqual(attachmentsOf(removeItem(items, 'p1')), [{ media_id: 'm2', display_order: 0, alt_text: null }])
  assert.equal(attachmentsOf(items).length, 2)
})
