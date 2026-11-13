import assert from 'node:assert/strict'
import { test } from 'node:test'
import { PageProcessingError, PdfBuildError, isAbortError } from '../../src/features/contract-review/pages/errors.ts'
import {
  canSendOriginalImage,
  fitWithin,
  isLowResolution,
  isSupportedImage,
  pagePoints,
  withinBackendBudget,
} from '../../src/features/contract-review/pages/limits.ts'
import { resourceStats } from '../../src/features/contract-review/pages/resourceStats.ts'

test('fitWithin scales to the long edge and keeps aspect', () => {
  assert.deepEqual(fitWithin({ width: 3000, height: 4000 }), { width: 1950, height: 2600 })
  assert.deepEqual(fitWithin({ width: 4000, height: 3000 }), { width: 2600, height: 1950 })
  const sq = fitWithin({ width: 3000, height: 3000 })
  assert.equal(sq.width, sq.height)
  assert.ok(sq.width * sq.height <= 5_500_000)
})

test('fitWithin never upscales and keeps edges >= 1', () => {
  assert.deepEqual(fitWithin({ width: 800, height: 600 }), { width: 800, height: 600 })
  assert.deepEqual(fitWithin({ width: 1, height: 1 }), { width: 1, height: 1 })
  const thin = fitWithin({ width: 10000, height: 100 })
  assert.equal(thin.width, 2600)
  assert.ok(thin.height >= 1)
})

test('fitWithin rejects invalid sizes and honours custom limits', () => {
  assert.throws(() => fitWithin({ width: 0, height: 10 }), RangeError)
  assert.throws(() => fitWithin({ width: NaN, height: 10 }), RangeError)
  const s = fitWithin({ width: 3000, height: 4000 }, { maxLongEdge: 320, maxPixels: 200000 })
  assert.ok(Math.max(s.width, s.height) <= 320)
})

test('pagePoints halves pixels', () => {
  assert.deepEqual(pagePoints({ width: 1950, height: 2600 }), { width: 975, height: 1300 })
})

test('withinBackendBudget is inclusive at the boundary', () => {
  assert.equal(withinBackendBudget({ width: 1300, height: 1300 }), false)
  assert.equal(withinBackendBudget({ width: 1250, height: 1100 }), true)
  assert.equal(withinBackendBudget({ width: 1500, height: 1000 }), true)
  assert.equal(withinBackendBudget({ width: 3000, height: 4000 }), false)
})

test('fitted pages always fit the backend budget', () => {
  for (const [width, height] of [[1, 1], [800, 600], [3000, 4000], [6000, 4000], [8000, 6000], [10000, 100], [100, 10000]]) {
    assert.ok(withinBackendBudget(pagePoints(fitWithin({ width, height }))), `${width}x${height}`)
  }
})

test('isLowResolution uses the long edge', () => {
  assert.equal(isLowResolution({ width: 1199, height: 800 }), true)
  assert.equal(isLowResolution({ width: 1200, height: 800 }), false)
})

test('isSupportedImage accepts jpeg/png only, with Android empty-type fallback', () => {
  assert.equal(isSupportedImage({ type: 'image/jpeg', name: 'a.jpg' }), true)
  assert.equal(isSupportedImage({ type: 'image/png', name: 'a.png' }), true)
  assert.equal(isSupportedImage({ type: '', name: 'IMG_1.JPG' }), true)
  assert.equal(isSupportedImage({ type: 'application/octet-stream', name: 'x.png' }), true)
  assert.equal(isSupportedImage({ type: '', name: 'IMG_1.HEIC' }), false)
  assert.equal(isSupportedImage({ type: 'image/heic', name: 'a.heic' }), false)
  assert.equal(isSupportedImage({ type: 'image/heif', name: 'a.heif' }), false)
  assert.equal(isSupportedImage({ type: 'image/webp', name: 'a.webp' }), false)
  assert.equal(isSupportedImage({ type: '', name: 'noext' }), false)
})

test('canSendOriginalImage checks bytes and pixels', () => {
  assert.equal(canSendOriginalImage({ size: 5e6 }, { width: 4000, height: 3000 }), true)
  assert.equal(canSendOriginalImage({ size: 5e6 }, { width: 6000, height: 4000 }), false)
  assert.equal(canSendOriginalImage({ size: 21 * 1024 * 1024 }, { width: 1000, height: 1000 }), false)
})

test('isAbortError and resourceStats', () => {
  assert.equal(isAbortError(new PdfBuildError('aborted')), true)
  assert.equal(isAbortError(new PageProcessingError('aborted')), true)
  assert.equal(isAbortError(new PdfBuildError('failed')), false)
  assert.equal(isAbortError(new Error()), false)
  assert.deepEqual({ ...resourceStats }, { liveCanvases: 0, liveObjectUrls: 0 })
})
