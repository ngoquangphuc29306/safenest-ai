import SavedContractsScreen from './SavedContractsScreen'
import { useContractHistory } from './useContractHistory'
import type { SafeRoomNavigationDestination } from '../safe-room/SafeRoom'

/** The signed-in user's real contract history. Mounting it is what starts the (cancellable) load. */
export default function LiveContractsScreen({ onNavigate, onOpenReview }: {
  onNavigate: (destination: SafeRoomNavigationDestination) => void
  onOpenReview: (reviewId: string) => void
}) {
  const history = useContractHistory()
  return (
    <SavedContractsScreen
      records={history.records}
      onRemove={() => undefined}
      onNavigate={onNavigate}
      live={{
        loading: history.loading, loadingMore: history.loadingMore, error: history.error, hasMore: history.hasMore,
        onRetry: history.reload, onLoadMore: history.loadMore, onOpen: onOpenReview,
        onDelete: (contractId) => { void history.remove(contractId) }, removing: history.removing,
        removeErrors: history.removeErrors, notice: history.notice, canLoadMore: history.canLoadMore,
      }}
    />
  )
}
