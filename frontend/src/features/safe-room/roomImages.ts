// Public room images: URL safety, ordering, a small request scheduler and the honest fallback texts. Pure (no React).
// The image bytes are public (`GET /api/v1/rooms/{id}/images/{image_id}/content`, no token), so a plain <img src> is used.
import { isFeatureDisabled } from '../landlord/landlordErrors.ts'
import type { PublicImageItem } from './types'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export interface RoomImageView { id: string; url: string; alt: string | null }
export type RoomImagesResult =
  | { status: 'ready'; listed: number; images: RoomImageView[] }
  | { status: 'disabled' }
  | { status: 'error' }
  | { status: 'aborted' }

/**
 * The only image address ever used: the backend's own content path for THIS listing and image, on the configured backend origin.
 * Anything else (another host, another listing, a query, a scheme, "..", encoded characters) is treated as "no image".
 */
export function resolveImageUrl(listingId: string, image: { image_id: string; content_url: string }, apiBase: string): string | null {
  if (!UUID.test(listingId) || !UUID.test(image.image_id)) return null
  return image.content_url === `/api/v1/rooms/${listingId}/images/${image.image_id}/content` ? `${apiBase}${image.content_url}` : null
}

export function usableImages(listingId: string, items: readonly PublicImageItem[], apiBase: string): RoomImageView[] {
  return [...items].sort((a, b) => a.display_order - b.display_order).flatMap((image) => {
    const url = resolveImageUrl(listingId, image, apiBase)
    return url ? [{ id: image.image_id, url, alt: image.alt_text }] : []
  })
}

/**
 * Loads image lists with at most `maxConcurrent` requests at a time and one request per listing. Successful lists are kept
 * in memory until the page is reloaded; failures are not, so the next card that needs them asks again.
 */
export function createImageLoader(fetchList: (listingId: string, signal: AbortSignal) => Promise<PublicImageItem[]>, apiBase: string, maxConcurrent = 3) {
  const cache = new Map<string, Promise<RoomImagesResult>>()
  const loaded = new Set<string>()
  const waiting: Array<() => void> = []
  let active = 0
  let controller = new AbortController()
  // The media router is behind one server flag: after one FEATURE_NOT_ENABLED nothing more is requested until a reload.
  let disabled = false

  // A finished request hands its slot straight to the next waiting one, so the limit can never be exceeded.
  function release() {
    const next = waiting.shift()
    if (next) next()
    else active -= 1
  }

  async function run(listingId: string, signal: AbortSignal): Promise<RoomImagesResult> {
    if (active >= maxConcurrent) await new Promise<void>((resolve) => waiting.push(resolve))
    else active += 1
    try {
      if (signal.aborted) return { status: 'aborted' }
      if (disabled) return { status: 'disabled' }
      const items = await fetchList(listingId, signal)
      loaded.add(listingId)
      return { status: 'ready', listed: items.length, images: usableImages(listingId, items, apiBase) }
    } catch (error) {
      if (signal.aborted) return { status: 'aborted' }
      if (!isFeatureDisabled(error)) return { status: 'error' }
      disabled = true
      return { status: 'disabled' }
    } finally {
      release()
    }
  }

  return {
    load(listingId: string): Promise<RoomImagesResult> {
      const cached = cache.get(listingId)
      if (cached) return cached
      if (disabled) return Promise.resolve({ status: 'disabled' })
      const promise: Promise<RoomImagesResult> = run(listingId, controller.signal).then((result) => {
        if (result.status !== 'ready' && cache.get(listingId) === promise) cache.delete(listingId)
        return result
      })
      cache.set(listingId, promise)
      return promise
    },
    /** Aborts every request that is in flight or queued (they resolve as `aborted`); finished lists stay cached. */
    cancelPending() {
      controller.abort()
      controller = new AbortController()
      for (const listingId of [...cache.keys()]) if (!loaded.has(listingId)) cache.delete(listingId)
    },
  }
}

export type ImageLoader = ReturnType<typeof createImageLoader>

/** The text shown instead of a photo; null means "show the photo" (or the loading skeleton while `result` is not there yet). */
export function imageNote(metadataCount: number, result: RoomImagesResult | null): string | null {
  if (metadataCount === 0) return 'Chưa có ảnh phòng'
  if (result === null || result.status === 'aborted') return null
  if (result.status === 'disabled') return 'Ảnh phòng chưa được bật trên máy chủ'
  if (result.status === 'error') return 'Không tải được ảnh'
  if (result.listed === 0) return 'Ảnh chưa xem được' // legacy listing: metadata only, no viewable file
  return result.images.length ? null : 'Không tải được ảnh'
}
