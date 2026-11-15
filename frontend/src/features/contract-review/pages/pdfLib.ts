// The only place pdf-lib is imported, so it stays out of the initial bundle.
export const loadPdfLib = () => import('pdf-lib')
