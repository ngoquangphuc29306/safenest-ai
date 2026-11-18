// The signed-in user's real contract/review history (no fixtures). Cancels in-flight requests when it is switched off
// or unmounted, so a late response can never replace newer data.
import { useCallback, useEffect, useRef, useState } from 'react'
import { createHistoryApi, loadHistory, type HistoryEntry } from '../../lib/api/historyApi'
import { getAccessToken } from '../../lib/auth/session'
import { describeFailure } from '../contract-review/useLiveReview'
import { formatDateTime } from '../contract-review/reportText'
import type { SavedContractRecord } from './types'
import { DELETION_ACCEPTED_TEXT, canLoadMore, canStartDelete, isAlreadyGone, keptCount, mergePage } from './deletion'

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
  const [removing, setRemoving] = useState<ReadonlySet<string>>(new Set())
  const [removeErrors, setRemoveErrors] = useState<Readonly<Record<string, string>>>({})
  const [notice, setNotice] = useState<string | null>(null)
  // Refs mirror the state the guards read, so two clicks inside one render are still blocked.
  const removingRef = useRef<Set<string>>(new Set())
  const loadingMoreRef = useRef(false)
  const loadingRef = useRef(true)
  const hasMoreRef = useRef(false)
  const deleted = useRef<Set<string>>(new Set())
  const deletes = useRef<Set<AbortController>>(new Set())

  const load = useCallback(async (offset: number) => {
    controller.current?.abort()
    const mine = new AbortController()
    controller.current = mine
    if (offset === 0) { loadingRef.current = true; loadingMoreRef.current = false; setLoading(true); setLoadingMore(false); setRecords([]) }
    else { loadingMoreRef.current = true; setLoadingMore(true) }
    setError(null)
    try {
      const page = await loadHistory(historyApi, offset, mine.signal)
      if (mine.signal.aborted) return
      const incoming = page.entries.map(toRecord)
      loaded.current = offset + keptCount(incoming, deleted.current)
      setRecords((current) => mergePage(current, incoming, deleted.current, offset === 0))
      hasMoreRef.current = page.hasMore
      setHasMore(page.hasMore)
    } catch (failure) {
      if (!mine.signal.aborted) setError(describeFailure(failure))
    } finally {
      if (!mine.signal.aborted) { loadingRef.current = false; loadingMoreRef.current = false; setLoading(false); setLoadingMore(false) }
    }
  }, [])

  const remove = useCallback(async (contractId: string) => {
    if (!canStartDelete({ loadingMore: loadingMoreRef.current, removing: removingRef.current }, contractId)) return
    const mine = new AbortController()
    deletes.current.add(mine)
    removingRef.current.add(contractId)
    setRemoving(new Set(removingRef.current))
    setRemoveErrors((current) => Object.fromEntries(Object.entries(current).filter(([id]) => id !== contractId)))
    setNotice(null)
    try {
      try {
        await historyApi.deleteContract(contractId, mine.signal)
      } catch (failure) {
        if (mine.signal.aborted) return
        if (!isAlreadyGone(failure)) { setRemoveErrors((current) => ({ ...current, [contractId]: describeFailure(failure) })); return }
        void load(0) // 404: the list was stale, so refresh it after dropping the card below
      }
      if (mine.signal.aborted) return
      deleted.current.add(contractId)
      loaded.current = Math.max(0, loaded.current - 1)
      setRecords((current) => current.filter((record) => record.id !== contractId))
      setNotice(DELETION_ACCEPTED_TEXT)
    } finally {
      deletes.current.delete(mine)
      removingRef.current.delete(contractId)
      if (!mine.signal.aborted) setRemoving(new Set(removingRef.current))
    }
  }, [load])

  useEffect(() => {
    const timer = window.setTimeout(() => { void load(0) }, 0)
    const pending = deletes.current
    return () => { window.clearTimeout(timer); controller.current?.abort(); pending.forEach((request) => request.abort()) }
  }, [load])

  return {
    records, loading, loadingMore, error, hasMore,
    reload: useCallback(() => { void load(0) }, [load]),
    loadMore: useCallback(() => {
      const state = { loading: loadingRef.current, loadingMore: loadingMoreRef.current, hasMore: hasMoreRef.current, removing: removingRef.current }
      if (canLoadMore(state)) void load(loaded.current)
    }, [load]),
    remove, removing, removeErrors, notice,
    canLoadMore: canLoadMore({ loading, loadingMore, hasMore, removing }),
  }
}
