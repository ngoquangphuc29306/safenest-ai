export type PageProcessingCode = 'decode-failed' | 'canvas-failed' | 'encode-failed' | 'aborted'

export class PageProcessingError extends Error {
  code: PageProcessingCode
  constructor(code: PageProcessingCode, options?: ErrorOptions) {
    super(code, options)
    this.name = 'PageProcessingError'
    this.code = code
  }
}

export type PdfBuildErrorCode = 'no-pages' | 'too-many-pages' | 'too-large' | 'aborted' | 'failed'

export class PdfBuildError extends Error {
  code: PdfBuildErrorCode
  constructor(code: PdfBuildErrorCode, options?: ErrorOptions) {
    super(code, options)
    this.name = 'PdfBuildError'
    this.code = code
  }
}

export function isAbortError(error: unknown): boolean {
  return (error instanceof PageProcessingError || error instanceof PdfBuildError) && error.code === 'aborted'
}
