// The one image-list loader of the tenant screens (SafeRoom cards, room detail): shared so a list already loaded for a card is
// not requested again by the detail screen.
import { useEffect, useState } from 'react'
import { API_BASE_URL } from '../../lib/api/client'
import { fetchRoomImages } from './roomApi'
import { createImageLoader, type RoomImagesResult } from './roomImages'

const loader = createImageLoader(fetchRoomImages, API_BASE_URL)

/** Called by a screen that goes away: its unfinished image-list requests are dropped. */
export const cancelRoomImageRequests = () => loader.cancelPending()

/** The image list of one room; null while loading. A room without image metadata makes no request. */
export function useRoomImages(listingId: string, metadataCount: number): RoomImagesResult | null {
  const [loaded, setLoaded] = useState<{ listingId: string; result: RoomImagesResult } | null>(null)
  useEffect(() => {
    if (metadataCount === 0) return
    let alive = true
    const request = () => void loader.load(listingId, metadataCount).then((result) => {
      if (!alive) return
      // Cancelled by another screen while this one still shows the room: ask again.
      if (result.status === 'aborted') request()
      else setLoaded({ listingId, result })
    })
    request()
    return () => { alive = false }
  }, [listingId, metadataCount])
  return loaded?.listingId === listingId ? loaded.result : null
}
