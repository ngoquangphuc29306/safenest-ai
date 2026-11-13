import assert from 'node:assert/strict'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { buildContractPdf } from '../../src/features/contract-review/pages/buildContractPdf.ts'
import { PdfBuildError } from '../../src/features/contract-review/pages/errors.ts'
import { MAX_PDF_BYTES } from '../../src/features/contract-review/pages/limits.ts'

const jpegBytes = readFileSync(new URL('../fixtures/pages/tiny-300x200.jpg', import.meta.url))
const page = (width: number, height: number) => ({ jpeg: new Blob([jpegBytes], { type: 'image/jpeg' }), size: { width, height } })
const today = () => '2026-11-12'
const MiB = 1024 * 1024

interface Case { name: string; sizes: [number, number][]; expect: 'ACCEPT' | 'REJECT'; reason: string }
const rep = (n: number, w: number, h: number): [number, number][] => Array.from({ length: n }, () => [w, h])
const cases: Case[] = [
  { name: 'p1-portrait', sizes: rep(1, 1950, 2600), expect: 'ACCEPT', reason: '1 page 1950x2600 (5.07 Mpx)' },
  { name: 'p2-mixed', sizes: [[1950, 2600], [2600, 1950]], expect: 'ACCEPT', reason: '2 pages portrait + landscape' },
  { name: 'p5-portrait', sizes: rep(5, 1950, 2600), expect: 'ACCEPT', reason: '5 pages at the page limit' },
  { name: 'p1-client-cap-2500x2200', sizes: rep(1, 2500, 2200), expect: 'ACCEPT', reason: '5.5 Mpx client cap' },
  { name: 'p1-budget-edge-3000x2000', sizes: rep(1, 3000, 2000), expect: 'ACCEPT', reason: 'exactly 6,000,000 px backend budget' },
  { name: 'p1-over-budget-3001x2000', sizes: rep(1, 3001, 2000), expect: 'REJECT', reason: '6,002,000 px exceeds backend budget' },
  { name: 'p5-over-budget-2600x2600', sizes: rep(5, 2600, 2600), expect: 'REJECT', reason: '6.76 Mpx per page exceeds backend budget' },
]

test('emit sample PDFs from the production builder', { skip: process.env.PDF_COMPAT_OUT ? false : 'set PDF_COMPAT_OUT=<dir> to emit PDFs for backend_pdf_probe.py' }, async () => {
  const dir = process.env.PDF_COMPAT_OUT as string
  mkdirSync(dir, { recursive: true })
  const manifest: Record<string, object> = {}
  for (const c of cases) {
    const file = await buildContractPdf(c.sizes.map(([w, h]) => page(w, h)), { today })
    const name = `${c.name}.pdf`
    writeFileSync(join(dir, name), new Uint8Array(await file.arrayBuffer()))
    // width_px/height_px = first page; pages_px = every page (the Size passed to the builder)
    manifest[name] = { pages: c.sizes.length, expect: c.expect, reason: c.reason, width_px: c.sizes[0][0], height_px: c.sizes[0][1], pages_px: c.sizes }
  }
  writeFileSync(join(dir, 'manifest.json'), JSON.stringify(manifest, null, 2))
})

test('the builder cannot produce a 6-page PDF', async () => {
  await assert.rejects(
    buildContractPdf(Array.from({ length: 6 }, () => page(300, 200))),
    (e) => e instanceof PdfBuildError && e.code === 'too-many-pages',
  )
})

// A valid JPEG padded with COM (0xFFFE) segments, each with a 65533-byte payload; decoders skip them.
function paddedJpeg(targetBytes: number): Blob {
  const com = new Uint8Array(2 + 65535)
  com.set([0xff, 0xfe, 0xff, 0xff])
  const count = Math.ceil((targetBytes - jpegBytes.length) / com.length)
  return new Blob([jpegBytes.subarray(0, 2), ...Array.from({ length: count }, () => com), jpegBytes.subarray(2)], { type: 'image/jpeg' })
}
const bigPages = (n: number) => {
  const jpeg = paddedJpeg(4.6 * MiB)
  return Array.from({ length: n }, () => ({ jpeg, size: { width: 1950, height: 2600 } }))
}

test('default maxBytes is the 20 MiB backend limit', () => {
  assert.equal(MAX_PDF_BYTES, 20 * MiB)
})

test('4 valid ~4.6 MiB pages (~18.4 MiB) still build and stay within 20 MiB', async () => {
  const file = await buildContractPdf(bigPages(4))
  assert.ok(file.size > 18 * MiB && file.size <= MAX_PDF_BYTES, `size ${file.size}`)
})

test('5 valid ~4.6 MiB pages fail safely with too-large and return no File', async () => {
  let result: unknown
  await assert.rejects(
    (async () => { result = await buildContractPdf(bigPages(5)) })(),
    (e) => e instanceof PdfBuildError && e.code === 'too-large',
  )
  assert.equal(result, undefined)
})
