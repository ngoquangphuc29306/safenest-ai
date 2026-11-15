import assert from 'node:assert/strict'
import { test } from 'node:test'
import { PageProcessingError } from '../../src/features/contract-review/pages/errors.ts'
import type { RasterResult } from '../../src/features/contract-review/pages/rasterizer.ts'
import { resourceStats } from '../../src/features/contract-review/pages/resourceStats.ts'
import { createThumbnailQueue, THUMBNAIL_OPTIONS } from '../../src/features/contract-review/pages/thumbnailQueue.ts'
import type { ThumbnailDone } from '../../src/features/contract-review/pages/thumbnailQueue.ts'

interface Job {
  file: File
  signal?: AbortSignal
  resolve(result: RasterResult): void
  reject(error: unknown): void
}

const flush = () => new Promise((resolve) => setImmediate(resolve))
const page = (id: string, problem?: 'decode-failed') => ({ id, file: new File(['x'], `${id}.jpg`, { type: 'image/jpeg' }), problem })
const result = (width = 2000, height = 1500): RasterResult => ({ jpeg: new Blob(['j']), size: { width: 320, height: 240 }, sourceSize: { width, height } })

function harness() {
  const jobs: Job[] = []
  let active = 0
  let maxActive = 0
  let urlCounter = 0
  const live = new Set<string>()
  const revoked: string[] = []
  const done: ThumbnailDone[] = []
  const failed: { id: string; error: unknown }[] = []
  let changes = 0
  const deps = {
    rasterize: (file: File, options: { maxLongEdge: number; maxPixels: number; quality: number; signal?: AbortSignal }) => {
      assert.deepEqual({ ...options, signal: undefined }, { ...THUMBNAIL_OPTIONS, signal: undefined })
      active++
      maxActive = Math.max(maxActive, active)
      return new Promise<RasterResult>((resolve, reject) => {
        jobs.push({
          file,
          signal: options.signal,
          resolve: (r) => { active--; resolve(r) },
          reject: (e) => { active--; reject(e) },
        })
      })
    },
    createObjectURL: () => {
      const url = `blob:t${++urlCounter}`
      live.add(url)
      return url
    },
    revokeObjectURL: (url: string) => {
      assert.ok(live.delete(url), `revoked unknown or already revoked ${url}`)
      revoked.push(url)
    },
    onDone: (r: ThumbnailDone) => done.push(r),
    onFailed: (id: string, error: unknown) => failed.push({ id, error }),
    onChange: () => { changes++ },
  }
  return { deps, jobs, live, revoked, done, failed, maxActive: () => maxActive, changes: () => changes }
}

test('processes one image at a time and pending reaches 0', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b'), page('c')])
  assert.equal(q.pending, 3)
  assert.equal(h.jobs.length, 1)
  for (let i = 0; i < 3; i++) {
    await flush()
    assert.equal(h.jobs.length, i + 1, 'next job starts only after the previous settled')
    h.jobs[i].resolve(result())
    await flush()
  }
  assert.equal(h.maxActive(), 1)
  assert.equal(q.pending, 0)
  assert.deepEqual(h.done.map((d) => d.id), ['a', 'b', 'c'])
  assert.deepEqual(h.done[0].sourceSize, { width: 2000, height: 1500 })
  assert.deepEqual([...q.urls.keys()], ['a', 'b', 'c'])
  assert.ok(h.changes() > 0)
  q.dispose()
})

test('sync skips pages with a problem and pages already known; does not enqueue twice', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('bad', 'decode-failed')])
  q.sync([page('a'), page('bad', 'decode-failed')])
  assert.equal(q.pending, 1)
  h.jobs[0].resolve(result())
  await flush()
  q.sync([page('a')])
  await flush()
  assert.equal(h.jobs.length, 1)
  q.dispose()
})

test('remove aborts the in-flight job, drops its result and lets the next one run', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b')])
  q.remove('a')
  assert.equal(h.jobs[0].signal?.aborted, true)
  assert.equal(q.pending, 1)
  assert.equal(h.jobs.length, 1, 'b waits until a has actually settled')
  h.jobs[0].resolve(result())
  await flush()
  assert.equal(h.live.size, 0, 'no URL created for a removed page')
  assert.equal(h.jobs.length, 2)
  h.jobs[1].resolve(result())
  await flush()
  assert.deepEqual(h.done.map((d) => d.id), ['b'])
  assert.deepEqual(h.failed, [])
  q.dispose()
})

test('remove revokes the URL of a finished thumbnail; sync removes pages that are gone', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b'), page('c')])
  for (let i = 0; i < 3; i++) {
    await flush()
    h.jobs[i].resolve(result())
    await flush()
  }
  const urlA = q.urls.get('a')
  q.remove('a')
  assert.deepEqual(h.revoked, [urlA])
  assert.equal(q.urls.has('a'), false)
  q.sync([page('c')])
  assert.deepEqual([...q.urls.keys()], ['c'])
  assert.equal(h.live.size, 1)
  q.dispose()
  assert.equal(h.live.size, 0)
})

test('a waiting (not started) page removed never runs', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b')])
  q.sync([page('a')])
  assert.equal(q.pending, 1)
  h.jobs[0].resolve(result())
  await flush()
  assert.equal(h.jobs.length, 1)
  q.dispose()
})

test('dispose revokes every URL, aborts in-flight work and drops late results', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b'), page('c')])
  h.jobs[0].resolve(result())
  await flush()
  const changesBefore = h.changes()
  q.dispose()
  assert.equal(h.live.size, 0)
  assert.equal(q.urls.size, 0)
  assert.equal(q.pending, 0)
  assert.equal(h.jobs[1].signal?.aborted, true)
  h.jobs[1].resolve(result())
  await flush()
  assert.equal(h.jobs.length, 2, 'c never starts after dispose')
  assert.equal(h.live.size, 0)
  assert.deepEqual(h.done.map((d) => d.id), ['a'])
  assert.equal(h.changes(), changesBefore, 'no callbacks after dispose')
  q.sync([page('d')])
  assert.equal(h.jobs.length, 2, 'a disposed queue ignores new work')
})

test('a late rejection after dispose is not reported as a failure', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a')])
  q.dispose()
  h.jobs[0].reject(new PageProcessingError('aborted'))
  await flush()
  assert.deepEqual(h.failed, [])
})

test('StrictMode restart: a new queue after dispose rebuilds every thumbnail', async () => {
  const h = harness()
  const pages = [page('a'), page('b')]
  const first = createThumbnailQueue(h.deps)
  first.sync(pages)
  first.dispose()
  const second = createThumbnailQueue(h.deps)
  second.sync(pages)
  assert.equal(second.pending, 2)
  h.jobs[0].resolve(result()) // the first queue's job settles late
  await flush()
  assert.equal(h.live.size, 0)
  assert.equal(h.jobs.length, 2, 'the old job settling does not start extra work')
  h.jobs[1].resolve(result())
  await flush()
  h.jobs[2].resolve(result())
  await flush()
  assert.deepEqual([...second.urls.keys()], ['a', 'b'])
  assert.equal(second.pending, 0)
  assert.deepEqual(h.done.map((d) => d.id), ['a', 'b'])
  second.dispose()
  assert.equal(h.live.size, 0)
})

test('rasterize failure reports the page id and error; the queue moves on', async () => {
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b')])
  const error = new PageProcessingError('decode-failed')
  h.jobs[0].reject(error)
  await flush()
  assert.deepEqual(h.failed, [{ id: 'a', error }])
  assert.equal(q.urls.has('a'), false)
  q.sync([page('a', 'decode-failed'), page('b')])
  h.jobs[1].resolve(result())
  await flush()
  assert.equal(h.jobs.length, 2, 'failed page is not retried')
  assert.equal(q.pending, 0)
  q.dispose()
})

test('resourceStats.liveObjectUrls goes up per thumbnail and back down symmetrically', async () => {
  const start = resourceStats.liveObjectUrls
  const h = harness()
  const q = createThumbnailQueue(h.deps)
  q.sync([page('a'), page('b')])
  h.jobs[0].resolve(result())
  await flush()
  h.jobs[1].resolve(result())
  await flush()
  assert.equal(resourceStats.liveObjectUrls, start + 2)
  q.remove('a')
  assert.equal(resourceStats.liveObjectUrls, start + 1)
  q.dispose()
  q.dispose()
  assert.equal(resourceStats.liveObjectUrls, start)
})
