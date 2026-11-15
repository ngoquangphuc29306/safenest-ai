export const MAX_PAGES = 5
export const MAX_PDF_BYTES = 20 * 1024 * 1024
export const MAX_LONG_EDGE_PX = 2600
export const MAX_PIXELS = 5_500_000
export const JPEG_QUALITY = 0.85
export const WARN_LONG_EDGE_PX = 1200
export const BACKEND_MAX_PAGE_PIXELS = 6_000_000
export const BACKEND_RENDER_SCALE = 2
// Backend MAX_IMAGE_PIXELS: larger original images are rejected (415).
export const BACKEND_MAX_IMAGE_PIXELS = 20_000_000

export interface Size {
  width: number
  height: number
}

function assertSize({ width, height }: Size): void {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    throw new RangeError('Invalid image size')
  }
}

export function fitWithin(
  size: Size,
  limits: { maxLongEdge: number; maxPixels: number } = { maxLongEdge: MAX_LONG_EDGE_PX, maxPixels: MAX_PIXELS },
): Size {
  assertSize(size)
  const { width, height } = size
  const scale = Math.min(1, limits.maxLongEdge / Math.max(width, height), Math.sqrt(limits.maxPixels / (width * height)))
  // floor so rounding never exceeds the ceilings
  return { width: Math.max(1, Math.floor(width * scale)), height: Math.max(1, Math.floor(height * scale)) }
}

export function pagePoints(size: Size): Size {
  return { width: size.width / BACKEND_RENDER_SCALE, height: size.height / BACKEND_RENDER_SCALE }
}

export function withinBackendBudget(points: Size): boolean {
  return points.width * BACKEND_RENDER_SCALE * points.height * BACKEND_RENDER_SCALE <= BACKEND_MAX_PAGE_PIXELS
}

export function isLowResolution(size: Size): boolean {
  return Math.max(size.width, size.height) < WARN_LONG_EDGE_PX
}

export function canSendOriginalImage(file: { size: number }, sourceSize: Size): boolean {
  return file.size <= MAX_PDF_BYTES && sourceSize.width * sourceSize.height <= BACKEND_MAX_IMAGE_PIXELS
}

export function isSupportedImage(file: { type: string; name: string }): boolean {
  if (file.type === 'image/jpeg' || file.type === 'image/png') return true
  // Android pickers may report no usable MIME type; fall back to the extension.
  return (file.type === '' || file.type === 'application/octet-stream') && /\.(jpe?g|png)$/i.test(file.name)
}
