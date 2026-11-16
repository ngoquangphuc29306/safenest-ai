// The signed-in landlord's own listings, one page at a time (GET /api/v1/landlord/listings). A request that is replaced or
// unmounted is aborted, so a late response can never overwrite newer data.
import { useCallback, useEffect, useRef, useState } from 'react'
import { createLandlordApi, type ListingSummary } from '../../lib/api/landlordApi'
import { getAccessToken } from '../../lib/auth/session'
import { describeLandlordError } from './landlordErrors'

const landlordApi = createLandlordApi(getAccessToken)

export function useLandlordListings(pageSize: number, enabled: boolean, userId: string | null) {
  const [items, setItems] = useState<ListingSummary[]>([])
  const [loading, setLoading] = useState(enabled)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [hasMore, setHasMore] = useState(false)
  const controller = useRef<AbortController | null>(null)
  const loaded = useRef(0)

  const load = useCallback(async (offset: number) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    if (offset === 0) { setLoading(true); setItems([]) } else setLoadingMore(true)
    setError(null)
    try {
      const page = await landlordApi.listListings(pageSize, offset, mine.signal)
      if (mine.signal.aborted) return
      loaded.current = offset + page.items.length
      setItems((current) => (offset === 0 ? [] : current).concat(page.items))
      setHasMore(page.hasMore)
    } catch (failure) {
      if (!mine.signal.aborted) setError(describeLandlordError(failure))
    } finally {
      if (!mine.signal.aborted) { setLoading(false); setLoadingMore(false) }
    }
  }, [pageSize])

  useEffect(() => {
    if (!enabled) return
    const timer = window.setTimeout(() => { void load(0) }, 0)
    return () => { window.clearTimeout(timer); controller.current?.abort() }
  }, [enabled, userId, load])

  return { items, loading, loadingMore, error, hasMore, reload: () => load(0), loadMore: () => load(loaded.current) }
}
