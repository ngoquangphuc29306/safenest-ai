import { useState } from 'react'
import { ArrowLeft, ArrowRight, FileText, Trash2 } from 'lucide-react'
import SafeNestBrand from '../../components/SafeNestBrand'
import StatusState from '../../components/ui/StatusState'
import type { ReviewResponse } from '../contract-review/types'
import { reviewStatusLabel } from '../contract-review/reportText'
import type { SafeRoomNavigationDestination } from '../safe-room/SafeRoom'
import { BottomNavigation } from '../safe-room/SafeRoom'
import type { SavedContractRecord } from './types'
import { deletionConfirmText } from './deletion'
import '../../components/ui/ui.css'
import './saved-contracts.css'

type ReportScreenComponent = (typeof import('../contract-review/ReportScreen'))['default']

interface SavedContractsScreenProps {
  records: SavedContractRecord[]
  onRemove: (recordId: string) => void
  onNavigate: (destination: SafeRoomNavigationDestination) => void
  /** Development preview only (fixture records, delete request, sample report). False for a real signed-in session. */
  preview?: boolean
  /** Real history of a signed-in session (from the API). When set, opening a record navigates to its stored review. */
  live?: {
    loading: boolean
    loadingMore: boolean
    error: string | null
    hasMore: boolean
    onRetry: () => void
    onLoadMore: () => void
    onOpen: (reviewId: string) => void
    onDelete: (contractId: string) => void
    removing: ReadonlySet<string>
    removeErrors: Readonly<Record<string, string>>
    notice: string | null
    canLoadMore: boolean
  }
}

/** Counts taken straight from the stored review; no verdict, score or progress is derived from them. */
function reviewSummaryLine(review: ReviewResponse | undefined): string | null {
  const report = review?.report
  if (!report) return null
  const findings = `${report.findings.length} điểm cần chú ý`
  return report.schema_version === '1.1'
    ? `${findings} · ${report.coverage.summary.incomplete_clauses} điều khoản chưa sàng lọc đầy đủ`
    : findings
}

function SavedContractCard({ record, onView, onRemove, preview, live, deletion }: {
  preview: boolean
  live: boolean
  /** Real deletion of a signed-in session's contract (undefined in the dev preview). */
  deletion?: { busy: boolean; locked: boolean; error?: string; onDelete: () => void }
  record: SavedContractRecord
  onView: () => void
  onRemove: () => void
}) {
  function requestRemoval() {
    if (!import.meta.env.DEV) return
    const confirmed = window.confirm(`Xóa “${record.fileName}” khỏi danh sách xem trước trên thiết bị này? Không có yêu cầu xóa nào được gửi đến máy chủ.`)
    if (confirmed) onRemove()
  }

  // aria-disabled (not `disabled`) keeps keyboard focus on the button while the request runs, like the review start button.
  const deleteInert = deletion !== undefined && (deletion.busy || deletion.locked)
  function requestDeletion() {
    if (!deletion || deleteInert) return
    if (window.confirm(deletionConfirmText(record.fileName))) deletion.onDelete()
  }

  const summary = reviewSummaryLine(record.review)
  // A real record without a review has nothing to open: say so instead of showing a disabled button.
  const canOpen = !live || record.reviewId !== undefined
  const inProgress = record.reviewStatus === 'queued' || record.reviewStatus === 'processing'

  return (
    <article className="saved-contract-card">
      <div className="saved-contract-card__document">
        <span className="saved-contract-card__file-icon" aria-hidden="true"><FileText /></span>
        <div className="saved-contract-card__file-copy">
          <h2 title={record.fileName}>{record.fileName}</h2>
          <p>
            {/* Only the parts that exist, separated by dots; a <time> only with a machine-readable timestamp (dev records have none). */}
            {[
              record.savedAt && (record.savedAtIso
                ? <time key="at" dateTime={record.savedAtIso}>{record.savedAt}</time>
                : <span key="at">{record.savedAt}</span>),
              record.fileSizeLabel && <span key="size">{record.fileSizeLabel}</span>,
              record.pageCount !== undefined && <span key="pages">{record.pageCount} trang scan</span>,
            ].filter(Boolean).flatMap((part, index) => index === 0 ? [part] : [<span key={`dot-${index}`} aria-hidden="true">·</span>, part])}
          </p>
        </div>
      </div>

      {record.reviewStatus ? (
        <section className="saved-contract-card__audit" aria-label="Kết quả rà soát">
          <span className={`saved-contract-card__status saved-contract-card__status--${record.reviewStatus}`}>
            {reviewStatusLabel[record.reviewStatus]}
          </span>
          {record.isSample && <span className="saved-contract-card__sample">Dữ liệu minh họa</span>}
          {summary && <p>{summary}</p>}
        </section>
      ) : (
        <p className="saved-contract-card__no-audit">
          {record.reviewUnavailable ? 'Không đọc được trạng thái rà soát lúc này. Hãy tải lại danh sách.' : 'Chưa có lần rà soát cho hợp đồng này.'}
        </p>
      )}

      {(canOpen || deletion || (import.meta.env.DEV && preview)) && (
        <div className="saved-contract-card__actions">
          {canOpen && (
            <button className="sn-button sn-button--secondary" type="button" onClick={onView}>
              {inProgress ? 'Xem tiến trình' : 'Xem kết quả'} <ArrowRight aria-hidden="true" />
            </button>
          )}
          {deletion && (
            <button
              className="sn-button sn-button--secondary saved-contract-card__remove" type="button"
              onClick={requestDeletion} aria-disabled={deleteInert || undefined} aria-busy={deletion.busy}
            >
              <Trash2 aria-hidden="true" /> {deletion.busy ? 'Đang gửi yêu cầu xóa…' : 'Xóa hợp đồng'}
            </button>
          )}
          {import.meta.env.DEV && preview && (
            <button className="sn-button sn-button--secondary saved-contract-card__remove" type="button" onClick={requestRemoval}>
              <Trash2 aria-hidden="true" /> Yêu cầu xóa
            </button>
          )}
        </div>
      )}
      {deletion?.error && <p className="saved-contract-card__error" role="alert">{deletion.error}</p>}
    </article>
  )
}

export default function SavedContractsScreen({ records, onRemove, onNavigate, preview = false, live }: SavedContractsScreenProps) {
  const [selectedRecord, setSelectedRecord] = useState<SavedContractRecord | null>(null)
  const [ReportScreen, setReportScreen] = useState<ReportScreenComponent | null>(null)
  const [review, setReview] = useState<ReviewResponse | null>(null)

  async function viewRecord(record: SavedContractRecord) {
    if (live) {                      // real history: the report is loaded from the server by id, never kept here
      if (record.reviewId) live.onOpen(record.reviewId)
      return
    }
    setSelectedRecord(record)
    setReview(record.review ?? null)
    if (record.review && import.meta.env.DEV && preview) {
      const module = await import('../contract-review/ReportScreen')
      setReportScreen(() => module.default)
    }
  }

  if (selectedRecord) {
    if (review && ReportScreen) {
      return (
        <ReportScreen
          review={review}
          fileName={selectedRecord.fileName}
          devNotice={selectedRecord.isSample ? 'Dữ liệu minh họa tổng hợp, không phải kết quả rà soát thật.' : undefined}
          onBack={() => setSelectedRecord(null)}
          isSaved
        />
      )
    }
    return (
      <main className="safe-room saved-contracts saved-contracts--detail" aria-label="Chi tiết hồ sơ đã rà soát">
        <header className="saved-contracts__detail-header">
          <button type="button" onClick={() => setSelectedRecord(null)} aria-label="Quay lại danh sách hợp đồng">
            <ArrowLeft aria-hidden="true" />
          </button>
          <h1>Báo cáo chi tiết</h1><span />
        </header>
        <section className="saved-contracts__unavailable">
          <FileText aria-hidden="true" />
          <h2>{selectedRecord.fileName}</h2>
          <p>Chưa có dữ liệu báo cáo chi tiết cho hồ sơ này. Không có kết quả rà soát thật được tạo.</p>
          <button className="sn-button sn-button--secondary" type="button" onClick={() => setSelectedRecord(null)}>Quay lại danh sách</button>
        </section>
      </main>
    )
  }

  const count = `${records.length}${live?.hasMore ? '+' : ''}`
  return (
    <main className="safe-room saved-contracts" aria-label="Hợp đồng đã rà soát">
      <header className="saved-contracts__header safenest-centered-header">
        <SafeNestBrand />
        <div className="saved-contracts__heading">
          <h1>Hợp đồng đã rà soát</h1>
          {!live?.loading && !live?.error && records.length > 0 && <span>{count}<span className="sn-visually-hidden"> hồ sơ</span></span>}
        </div>
      </header>

      {import.meta.env.DEV && preview && <p className="saved-contracts__dev-note">DEV PREVIEW · Hồ sơ và tóm tắt minh họa, chỉ lưu trong bộ nhớ phiên này.</p>}

      {/* Always mounted (hidden while empty) so the outcome is announced when it arrives. */}
      <p className="saved-contracts__notice" role="status">{live?.notice ?? ''}</p>

      <div className="saved-contracts__list">
        {/* Always mounted, so the count is announced when it arrives (a region inserted with its text often is not). */}
        <p className="sn-visually-hidden" role="status">{!live?.loading && !live?.error && records.length > 0 ? `Đã tải ${count} hồ sơ.` : ''}</p>
        {live?.loading ? (
          <StatusState kind="loading" title="Đang tải danh sách hợp đồng…" message="Danh sách được lấy từ tài khoản của bạn." />
        ) : live?.error ? (
          <StatusState kind="error" title="Không tải được danh sách" message={live.error} onRetry={live.onRetry} />
        ) : records.length ? (
          <>
            <ul className="saved-contracts__items" aria-label="Danh sách hồ sơ đã lưu">
              {records.map((record) => (
                <li key={record.id}>
                  <SavedContractCard
                    record={record}
                    onView={() => { void viewRecord(record) }}
                    onRemove={() => onRemove(record.id)}
                    preview={preview}
                    live={live !== undefined}
                    deletion={live && {
                      busy: live.removing.has(record.id), locked: live.loadingMore, error: live.removeErrors[record.id],
                      onDelete: () => live.onDelete(record.id),
                    }}
                  />
                </li>
              ))}
            </ul>
            {live?.hasMore && (
              <button className="sn-button sn-button--secondary saved-contracts__more" type="button" onClick={() => { if (live.canLoadMore) live.onLoadMore() }}
                aria-disabled={!live.canLoadMore || undefined} aria-busy={live.loadingMore}>
                {live.loadingMore ? 'Đang tải…' : 'Tải thêm'}
              </button>
            )}
          </>
        ) : (
          <StatusState
            kind="empty"
            title="Chưa có hợp đồng nào"
            message="Hợp đồng bạn tải lên để rà soát sẽ xuất hiện tại đây."
            action={{ label: 'Tải hợp đồng lên', onClick: () => onNavigate('ai-review') }}
          />
        )}
      </div>

      <BottomNavigation
        activeDestination="contracts"
        enabledDestinations={['home', 'safe-room', 'contracts', 'account']}
        onNavigate={onNavigate}
      />
    </main>
  )
}
