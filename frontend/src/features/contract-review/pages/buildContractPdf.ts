import { PdfBuildError } from './errors.ts'
import { MAX_PAGES, MAX_PDF_BYTES, pagePoints } from './limits.ts'
import type { Size } from './limits.ts'
import { loadPdfLib } from './pdfLib.ts'

export interface PdfPageInput {
  jpeg: Blob
  size: Size
}

export interface PdfBuildOptions {
  signal?: AbortSignal
  onProgress?: (done: number, total: number) => void
  today?: () => string
  maxBytes?: number
  load?: typeof loadPdfLib
}

/** YYYY-MM-DD on the device's own calendar (toISOString is UTC: a Vietnamese user before 07:00 would get yesterday). */
export function localDateString(now: Date = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) throw new PdfBuildError('aborted')
}

export async function buildContractPdf(pages: readonly PdfPageInput[], options: PdfBuildOptions = {}): Promise<File> {
  const { signal, onProgress, today = localDateString, maxBytes = MAX_PDF_BYTES, load = loadPdfLib } = options
  if (pages.length === 0) throw new PdfBuildError('no-pages')
  if (pages.length > MAX_PAGES) throw new PdfBuildError('too-many-pages')
  throwIfAborted(signal)

  try {
    const { PDFDocument } = await load()
    throwIfAborted(signal)
    const doc = await PDFDocument.create({ updateMetadata: false })
    for (const [index, { jpeg, size }] of pages.entries()) {
      const { width, height } = pagePoints(size)
      // One page's bytes at a time; the reference dies with this iteration.
      const image = await doc.embedJpg(await jpeg.arrayBuffer())
      doc.addPage([width, height]).drawImage(image, { x: 0, y: 0, width, height })
      onProgress?.(index + 1, pages.length)
      throwIfAborted(signal)
    }
    const bytes = await doc.save({ useObjectStreams: false })
    // save() cannot be cancelled; drop its result if the caller aborted meanwhile.
    throwIfAborted(signal)
    if (bytes.byteLength > maxBytes) throw new PdfBuildError('too-large')
    return new File([bytes as BlobPart], `hop-dong-${today()}-${pages.length}-trang.pdf`, { type: 'application/pdf' })
  } catch (error) {
    if (error instanceof PdfBuildError) throw error
    throw new PdfBuildError('failed', { cause: error })
  }
}
