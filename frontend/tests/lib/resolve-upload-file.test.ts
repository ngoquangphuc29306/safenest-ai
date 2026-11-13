import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { isAbortError, PageProcessingError, PdfBuildError } from '../../src/features/contract-review/pages/errors.ts'
import type { Rasterizer } from '../../src/features/contract-review/pages/rasterizer.ts'
import { resolveUploadFile } from '../../src/features/contract-review/pages/resolveUploadFile.ts'
import type { ContractPage } from '../../src/features/contract-review/pages/types.ts'

const jpegBytes = readFileSync(new URL('../fixtures/pages/tiny-300x200.jpg', import.meta.url))
const makePage = (id: string, extra: Partial<ContractPage> = {}): ContractPage => ({
  id,
  file: new File([jpegBytes], `${id}.jpg`, { type: 'image/jpeg' }),
  warnings: [],
  ...extra,
})

function fakeRasterizer(onCall?: () => void | Promise<void>) {
  const calls: string[] = []
  let inFlight = 0
  let maxInFlight = 0
  const rasterizer: Rasterizer = {
    async rasterize(file) {
      inFlight++
      maxInFlight = Math.max(maxInFlight, inFlight)
      try {
        calls.push(file.name)
        await new Promise((resolve) => setTimeout(resolve, 1))
        await onCall?.()
        return { jpeg: new Blob([jpegBytes], { type: 'image/jpeg' }), size: { width: 1950, height: 2600 }, sourceSize: { width: 3000, height: 4000 } }
      } finally {
        inFlight--
      }
    },
  }
  return { rasterizer, calls, maxInFlight: () => maxInFlight }
}

test('file kind returns the exact file without rasterizing', async () => {
  const f = fakeRasterizer()
  const file = new File(['x'], 'a.pdf', { type: 'application/pdf' })
  assert.equal(await resolveUploadFile({ kind: 'file', file }, { rasterizer: f.rasterizer }), file)
  assert.equal(f.calls.length, 0)
})

test('one page always returns the original, even when huge or of unknown size', async () => {
  for (const sourceSize of [{ width: 6000, height: 4000 }, undefined]) {
    const f = fakeRasterizer()
    const page = makePage('p1', { sourceSize })
    assert.equal(await resolveUploadFile({ kind: 'pages', pages: [page] }, { rasterizer: f.rasterizer }), page.file)
    assert.equal(f.calls.length, 0)
  }
})

test('two pages become a PDF, rasterized sequentially in order, progress (1,2),(2,2)', async () => {
  const f = fakeRasterizer()
  const progress: [number, number][] = []
  const file = await resolveUploadFile(
    { kind: 'pages', pages: [makePage('a'), makePage('b')] },
    { rasterizer: f.rasterizer, onProgress: (d, t) => progress.push([d, t]) },
  )
  assert.equal(file.type, 'application/pdf')
  assert.deepEqual(f.calls, ['a.jpg', 'b.jpg'])
  assert.equal(f.maxInFlight(), 1)
  assert.deepEqual(progress, [[1, 2], [2, 2]])
})

test('abort after page 1 surfaces as abort and page 2 is never rasterized', async () => {
  const controller = new AbortController()
  const f = fakeRasterizer(() => controller.abort())
  await assert.rejects(
    resolveUploadFile({ kind: 'pages', pages: [makePage('a'), makePage('b')] }, { rasterizer: f.rasterizer, signal: controller.signal }),
    (e) => isAbortError(e) && e instanceof PdfBuildError,
  )
  assert.deepEqual(f.calls, ['a.jpg'])
})

test('rasterizer abort error becomes PdfBuildError(aborted)', async () => {
  const rasterizer: Rasterizer = { rasterize: () => Promise.reject(new PageProcessingError('aborted')) }
  await assert.rejects(
    resolveUploadFile({ kind: 'pages', pages: [makePage('a'), makePage('b')] }, { rasterizer }),
    (e) => e instanceof PdfBuildError && e.code === 'aborted',
  )
})

test('page with a problem throws failed before any rasterizing', async () => {
  const f = fakeRasterizer()
  await assert.rejects(
    resolveUploadFile({ kind: 'pages', pages: [makePage('a'), makePage('b', { problem: 'decode-failed' })] }, { rasterizer: f.rasterizer }),
    (e) => e instanceof PdfBuildError && e.code === 'failed',
  )
  assert.equal(f.calls.length, 0)
})

test('canvas-failed propagates unchanged', async () => {
  const error = new PageProcessingError('canvas-failed')
  const rasterizer: Rasterizer = { rasterize: () => Promise.reject(error) }
  await assert.rejects(resolveUploadFile({ kind: 'pages', pages: [makePage('a'), makePage('b')] }, { rasterizer }), (e) => e === error)
})

test('zero pages throws no-pages', async () => {
  const f = fakeRasterizer()
  await assert.rejects(
    resolveUploadFile({ kind: 'pages', pages: [] }, { rasterizer: f.rasterizer }),
    (e) => e instanceof PdfBuildError && e.code === 'no-pages',
  )
})
