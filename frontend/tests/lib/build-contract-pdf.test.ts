import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { PDFArray, PDFDict, PDFDocument, PDFName, PDFRawStream } from 'pdf-lib'
import type { PDFObject } from 'pdf-lib'
import { buildContractPdf, localDateString } from '../../src/features/contract-review/pages/buildContractPdf.ts'
import { PdfBuildError } from '../../src/features/contract-review/pages/errors.ts'

const jpegBytes = readFileSync(new URL('../fixtures/pages/tiny-300x200.jpg', import.meta.url))
const page = (width: number, height: number) => ({ jpeg: new Blob([jpegBytes], { type: 'image/jpeg' }), size: { width, height } })
const two = () => [page(1950, 2600), page(2600, 1950)]
const today = () => '2026-11-12'

async function load(file: File) {
  return PDFDocument.load(new Uint8Array(await file.arrayBuffer()), { updateMetadata: false })
}

async function codeOf(promise: Promise<unknown>) {
  try {
    await promise
  } catch (error) {
    assert.ok(error instanceof PdfBuildError)
    return error.code
  }
  assert.fail('expected rejection')
}

test('pages keep order and size (points = px / 2)', async () => {
  const file = await buildContractPdf(two(), { today })
  assert.equal(file.type, 'application/pdf')
  const doc = await load(file)
  assert.equal(doc.getPageCount(), 2)
  assert.deepEqual(doc.getPage(0).getSize(), { width: 975, height: 1300 })
  assert.deepEqual(doc.getPage(1).getSize(), { width: 1300, height: 975 })
})

test('a single page is valid', async () => {
  const doc = await load(await buildContractPdf([page(300, 200)]))
  assert.equal(doc.getPageCount(), 1)
})

test('flat PDF: no Info dict, metadata, encryption or active content', async () => {
  const doc = await load(await buildContractPdf(two(), { today }))
  // read before the getters, which lazily create an Info dict
  assert.equal(doc.context.trailerInfo.Info, undefined)
  assert.equal(doc.context.trailerInfo.Encrypt, undefined)
  for (const getter of ['getTitle', 'getAuthor', 'getSubject', 'getKeywords', 'getProducer', 'getCreator', 'getCreationDate', 'getModificationDate'] as const) {
    assert.equal(doc[getter](), undefined, getter)
  }
  for (const key of ['AcroForm', 'Names', 'OpenAction', 'AA', 'Metadata', 'Outlines', 'JavaScript']) {
    assert.equal(doc.catalog.get(PDFName.of(key)), undefined, key)
  }
    const pageNodes = doc.context.enumerateIndirectObjects().map(([, o]: [unknown, PDFObject]) => o).filter((o) => o instanceof PDFDict && o.get(PDFName.of('Type')) === PDFName.of('Page'))
  assert.equal(pageNodes.length, 2)
  for (const node of pageNodes) {
    for (const key of ['Rotate', 'AA']) assert.equal(node.get(PDFName.of(key)), undefined, key)
    // pdf-lib always writes an empty Annots array; what matters is that there are no annotations.
    const annots = node.get(PDFName.of('Annots'))
    assert.ok(annots === undefined || (annots instanceof PDFArray && annots.size() === 0))
    const xobjects = node.lookup(PDFName.of('Resources'), PDFDict).lookup(PDFName.of('XObject'), PDFDict)
    assert.ok(xobjects)
    const images = xobjects.keys().map((k) => xobjects.lookup(k)).filter((o) => o instanceof PDFRawStream)
    assert.equal(images.length, 1)
    assert.equal(images[0].dict.get(PDFName.of('Subtype')), PDFName.of('Image'))
    const filter = images[0].dict.lookup(PDFName.of('Filter'))
    assert.equal(filter instanceof PDFArray ? filter.get(0) : filter, PDFName.of('DCTDecode'))
  }
})

test('file name', async () => {
  const file = await buildContractPdf(two(), { today })
  assert.match(file.name, /^hop-dong-\d{4}-\d{2}-\d{2}-2-trang\.pdf$/)
  assert.equal(file.name, 'hop-dong-2026-11-12-2-trang.pdf')
})

// Built with the local-time constructor, so the expected date holds in every machine timezone (UTC would shift it).
test('localDateString uses the device date, not UTC', () => {
  assert.equal(localDateString(new Date(2026, 10, 12, 0, 30)), '2026-11-12')
  assert.equal(localDateString(new Date(2026, 10, 12, 23, 45)), '2026-11-12')
  assert.equal(localDateString(new Date(2027, 0, 5, 6, 0)), '2027-01-05')
})

test('the default file name carries the local date', async () => {
  const file = await buildContractPdf([page(300, 200)])
  assert.equal(file.name, `hop-dong-${localDateString()}-1-trang.pdf`)
})

test('page count bounds', async () => {
  assert.equal(await codeOf(buildContractPdf([])), 'no-pages')
  assert.equal(await codeOf(buildContractPdf(Array.from({ length: 6 }, () => page(300, 200)))), 'too-many-pages')
})

test('aborts before start and from onProgress', async () => {
  assert.equal(await codeOf(buildContractPdf(two(), { signal: AbortSignal.abort() })), 'aborted')
  const controller = new AbortController()
  const result = buildContractPdf(two(), {
    signal: controller.signal,
    onProgress: (done) => {
      if (done === 1) controller.abort()
    },
  })
  assert.equal(await codeOf(result), 'aborted')
})

test('maxBytes -> too-large', async () => {
  assert.equal(await codeOf(buildContractPdf(two(), { maxBytes: 1000 })), 'too-large')
})

test('onProgress reports each page', async () => {
  const calls: Array<[number, number]> = []
  await buildContractPdf(two(), { onProgress: (d, t) => calls.push([d, t]) })
  assert.deepEqual(calls, [[1, 2], [2, 2]])
})

test('a failing loader -> failed with cause', async () => {
  const cause = new Error('chunk 404')
  try {
    await buildContractPdf(two(), { load: () => Promise.reject(cause) })
    assert.fail('expected rejection')
  } catch (error) {
    assert.ok(error instanceof PdfBuildError)
    assert.equal(error.code, 'failed')
    assert.equal(error.cause, cause)
  }
})
