import assert from 'node:assert/strict'
import { test } from 'node:test'
import { startGate } from '../../src/features/contract-review/pages/startGate.ts'
import type { ContractPage } from '../../src/features/contract-review/pages/types.ts'

const MiB = 1024 * 1024
const page = (id: string, extra: Partial<ContractPage> = {}, size = 100_000): ContractPage =>
  ({ id, file: { size } as File, warnings: [], sourceSize: { width: 2000, height: 3000 }, ...extra })
const base = { mode: 'pages' as const, hasFile: false, pending: 0, acknowledged: true }

test('file mode: a file and the acknowledgement allow the start', () => {
  assert.deepEqual(startGate({ ...base, mode: 'file', hasFile: true, pages: [] }), { allowed: true })
})

test('file mode: no file is nothing-selected, even when acknowledged', () => {
  assert.deepEqual(startGate({ ...base, mode: 'file', hasFile: false, pages: [] }), { allowed: false, reason: 'nothing-selected' })
})

test('file mode: not acknowledged blocks', () => {
  assert.deepEqual(startGate({ ...base, mode: 'file', hasFile: true, pages: [], acknowledged: false }), { allowed: false, reason: 'not-acknowledged' })
})

test('pages mode: no pages is nothing-selected', () => {
  assert.deepEqual(startGate({ ...base, pages: [] }), { allowed: false, reason: 'nothing-selected' })
})

test('pages mode: a page with a problem blocks before pending thumbnails', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a'), page('b', { problem: 'decode-failed' })], pending: 1 }),
    { allowed: false, reason: 'page-problem' })
})

test('pages mode: pending thumbnails block', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a'), page('b')], pending: 1 }), { allowed: false, reason: 'thumbnails-pending' })
})

test('pages mode: one page over 20 MiB is single-image-too-large', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a', {}, 21 * MiB)] }), { allowed: false, reason: 'single-image-too-large' })
})

test('pages mode: one page over 20 Mpx is single-image-too-large', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a', { sourceSize: { width: 6000, height: 4000 } })] }),
    { allowed: false, reason: 'single-image-too-large' })
})

test('pages mode: one page with an unknown source size is single-image-too-large', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a', { sourceSize: undefined })] }), { allowed: false, reason: 'single-image-too-large' })
})

test('pages mode: an oversized single page blocks before the acknowledgement', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a', {}, 21 * MiB)], acknowledged: false }),
    { allowed: false, reason: 'single-image-too-large' })
})

test('pages mode: two oversized pages are not blocked by the single-image rule', () => {
  const big = { sourceSize: { width: 6000, height: 4000 } }
  assert.deepEqual(startGate({ ...base, pages: [page('a', big, 21 * MiB), page('b', big)] }), { allowed: true })
})

test('pages mode: one valid page and the acknowledgement allow the start', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a')] }), { allowed: true })
})

test('pages mode: one valid page without the acknowledgement blocks', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a')], acknowledged: false }), { allowed: false, reason: 'not-acknowledged' })
})

test('pages mode: several valid pages without the acknowledgement block', () => {
  assert.deepEqual(startGate({ ...base, pages: [page('a'), page('b')], acknowledged: false }), { allowed: false, reason: 'not-acknowledged' })
})
