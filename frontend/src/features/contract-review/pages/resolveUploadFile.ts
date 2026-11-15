import { buildContractPdf } from './buildContractPdf.ts'
import { PageProcessingError, PdfBuildError, isAbortError } from './errors.ts'
import { JPEG_QUALITY, MAX_LONG_EDGE_PX, MAX_PIXELS } from './limits.ts'
import type { Size } from './limits.ts'
import type { Rasterizer } from './rasterizer.ts'
import type { ContractPage } from './types.ts'

export type UploadSource = { kind: 'file'; file: File } | { kind: 'pages'; pages: readonly ContractPage[] }

export interface PrepareDeps {
  rasterizer: Rasterizer
  signal?: AbortSignal
  // Reports rasterizing page by page; the (fast) PDF assembly step does not report.
  onProgress?: (done: number, total: number) => void
}

/** The single place deciding what is uploaded: the original file, or a PDF merged from 2+ pages. */
export async function resolveUploadFile(source: UploadSource, { rasterizer, signal, onProgress }: PrepareDeps): Promise<File> {
  if (source.kind === 'file') return source.file
  const { pages } = source
  // Policy: one page is returned as-is even if it has a `problem` or is oversized; startGate blocks those earlier.
  if (pages.length === 1) return pages[0].file
  if (pages.length === 0) throw new PdfBuildError('no-pages')
  if (pages.some((page) => page.problem)) throw new PdfBuildError('failed')

  try {
    const rasterized: { jpeg: Blob; size: Size }[] = []
    for (const page of pages) {
      if (signal?.aborted) throw new PdfBuildError('aborted')
      const { jpeg, size } = await rasterizer.rasterize(page.file, {
        maxLongEdge: MAX_LONG_EDGE_PX,
        maxPixels: MAX_PIXELS,
        quality: JPEG_QUALITY,
        signal,
      })
      rasterized.push({ jpeg, size })
      if (!signal?.aborted) onProgress?.(rasterized.length, pages.length)
    }
    return await buildContractPdf(rasterized, { signal })
  } catch (error) {
    if (error instanceof PageProcessingError && isAbortError(error)) throw new PdfBuildError('aborted', { cause: error })
    throw error
  }
}
