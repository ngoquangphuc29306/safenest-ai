// The signed-in user's real contract/review history (no fixtures). Cancels in-flight requests when it is switched off
// or unmounted, so a late response can never replace newer data.
import { useCallback, useEffect, useRef, useState } from 'react'
import { createHistoryApi, loadHistory, type HistoryEntry } from '../../lib/api/historyApi'
import { getAccessToken } from '../../lib/auth/session'
import { describeFailure } from '../contract-review/useLiveReview'
import { formatDateTime } from '../contract-review/reportText'
import type { SavedContractRecord } from './types'

const historyApi = createHistoryApi(getAccessToken)

function sizeLabel(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

export function toRecord(entry: HistoryEntry & { reviewError?: boolean }): SavedContractRecord {
  const { contract, review } = entry
  const savedAtIso = review?.created_at ?? contract.created_at
  return {
    id: contract.contract_id,
    fileName: contract.original_filename,
    fileSizeLabel: sizeLabel(contract.size_bytes),
    savedAt: formatDateTime(savedAtIso) ?? '',
    // Only a timestamp the app could read is exposed as machine-readable; an unreadable one shows no date at all.
    savedAtIso: formatDateTime(savedAtIso) ? savedAtIso : undefined,
    reviewStatus: review?.status,
    review: review ?? undefined,
    reviewId: review?.review_id,
    reviewUnavailable: entry.reviewError === true,
  }
}

export function useContractHistory() {
  const [records, setRecords] = useState<SavedContractRecord[]>([])
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [hasMore, setHasMore] = useState(false)
  const controller = useRef<AbortController | null>(null)
  const loaded = useRef(0)

  const load = useCallback(async (offset: number) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    if (offset === 0) { setLoading(true); setRecords([]) } else setLoadingMore(true)
    setError(null)
    try {
      const page = await loadHistory(historyApi, offset, mine.signal)
      if (mine.signal.aborted) return
      loaded.current = offset + page.entries.length
      setRecords((current) => (offset === 0 ? [] : current).concat(page.entries.map(toRecord)))
      setHasMore(page.hasMore)
    } catch (failure) {
      if (!mine.signal.aborted) setError(describeFailure(failure))
    } finally {
      if (!mine.signal.aborted) { setLoading(false); setLoadingMore(false) }
    }
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => { void load(0) }, 0)
    return () => { window.clearTimeout(timer); controller.current?.abort() }
  }, [load])

  return {
    records, loading, loadingMore, error, hasMore,
    reload: useCallback(() => { void load(0) }, [load]),
    loadMore: useCallback(() => { void load(loaded.current) }, [load]),
  }
}
