import { useState } from 'react'
import SafeNestBrand from '../../components/SafeNestBrand'
import type { ReviewResponse } from '../contract-review/types'
import { reviewStatusLabel } from '../contract-review/reportText'
import type { SafeRoomNavigationDestination } from '../safe-room/SafeRoom'
import { BottomNavigation } from '../safe-room/SafeRoom'
import type { SavedContractRecord } from './types'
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
  }
}

function DocumentIcon({ className = '' }: { className?: string }) {
  return <svg className={className} viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l5 5v13H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm8 1v5h5M8 13h8M8 17h6" /></svg>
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

function SavedContractCard({ record, onView, onRemove, preview, live }: {
  preview: boolean
  live: boolean
  record: SavedContractRecord
  onView: () => void
  onRemove: () => void
}) {
  function requestRemoval() {
    if (!import.meta.env.DEV) return
    const confirmed = window.confirm(`Xóa “${record.fileName}” khỏi danh sách xem trước trên thiết bị này? Không có yêu cầu xóa nào được gửi đến máy chủ.`)
    if (confirmed) onRemove()
  }

  return (
    <article className="saved-contract-card">
      <div className="saved-contract-card__document">
        <span className="saved-contract-card__file-icon" aria-hidden="true"><DocumentIcon /><b>PDF</b></span>
        <div className="saved-contract-card__file-copy">
          <h2 title={record.fileName}>{record.fileName}</h2>
          <p>
            <span>{record.savedAt}</span>
            {record.fileSizeLabel && <><i aria-hidden="true">•</i><span>{record.fileSizeLabel}</span></>}
            {record.pageCount !== undefined && <><i aria-hidden="true">•</i><span>▱ {record.pageCount} trang scan</span></>}
          </p>
        </div>
      </div>

      {record.reviewStatus ? (
        <section className="saved-contract-card__audit" aria-label="Trạng thái rà soát">
          <h3>Kết quả rà soát {record.isSample && <small>Dữ liệu minh họa</small>}</h3>
          <div className="saved-contract-card__audit-summary">
            <span className={`saved-contract-card__status saved-contract-card__status--${record.reviewStatus}`}>
              {reviewStatusLabel[record.reviewStatus]}
            </span>
            {reviewSummaryLine(record.review) && <p>{reviewSummaryLine(record.review)}</p>}
          </div>
        </section>
      ) : (
        <p className="saved-contract-card__no-audit">
          {record.reviewUnavailable ? 'Không đọc được trạng thái rà soát lúc này. Hãy tải lại danh sách.' : 'Chưa có dữ liệu rà soát cho hồ sơ này.'}
        </p>
      )}

      <div className="saved-contract-card__actions">
        <button className="saved-contract-card__view" type="button" onClick={onView} disabled={live && !record.reviewId}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.4-6 9.5-6 9.5 6 9.5 6-3.4 6-9.5 6-9.5-6-9.5-6Z" /><circle cx="12" cy="12" r="2.5" /></svg>
          {record.reviewStatus === 'queued' || record.reviewStatus === 'processing' ? 'Xem tiến trình' : 'Xem kết quả'}
        </button>
        {import.meta.env.DEV && preview && (
          <button className="saved-contract-card__remove" type="button" onClick={requestRemoval}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3" /></svg>
            Yêu cầu xóa
          </button>
        )}
      </div>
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
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg>
          </button>
          <h1>Báo cáo chi tiết</h1><span />
        </header>
        <section className="saved-contracts__unavailable">
          <DocumentIcon />
          <h2>{selectedRecord.fileName}</h2>
          <p>Chưa có dữ liệu báo cáo chi tiết cho hồ sơ này. Không có kết quả rà soát thật được tạo.</p>
          <button type="button" onClick={() => setSelectedRecord(null)}>Quay lại danh sách</button>
        </section>
      </main>
    )
  }

  return (
    <main className="safe-room saved-contracts" aria-label="Hợp đồng đã rà soát">
      <header className="saved-contracts__header safenest-centered-header">
        <SafeNestBrand />
        <div className="saved-contracts__heading">
          <h1><DocumentIcon /> Danh sách hợp đồng đã rà soát</h1>
          <span>{records.length}{live?.hasMore ? '+' : ''} hồ sơ</span>
        </div>
      </header>

      {import.meta.env.DEV && preview && <p className="saved-contracts__dev-note">DEV PREVIEW · Hồ sơ và tóm tắt minh họa, chỉ lưu trong bộ nhớ phiên này.</p>}

      {live?.loading ? (
        <section className="saved-contracts__empty" role="status" aria-live="polite">
          <h2>Đang tải danh sách hợp đồng…</h2>
        </section>
      ) : live?.error ? (
        <section className="saved-contracts__empty" role="alert">
          <h2>Không tải được danh sách</h2>
          <p>{live.error}</p>
          <button type="button" onClick={live.onRetry}>Thử lại</button>
        </section>
      ) : records.length ? (
        <section className="saved-contracts__list" aria-label="Danh sách hồ sơ đã lưu" aria-live="polite">
          {records.map((record) => (
            <SavedContractCard
              key={record.id}
              record={record}
              onView={() => { void viewRecord(record) }}
              onRemove={() => onRemove(record.id)}
              preview={preview}
              live={live !== undefined}
            />
          ))}
          {live?.hasMore && (
            <button className="saved-contracts__more" type="button" onClick={live.onLoadMore} disabled={live.loadingMore}>
              {live.loadingMore ? 'Đang tải…' : 'Tải thêm'}
            </button>
          )}
        </section>
      ) : (
        <section className="saved-contracts__empty" aria-live="polite">
          <span aria-hidden="true"><DocumentIcon /></span>
          <h2>Chưa có hợp đồng đã rà soát</h2>
          <p>Các hợp đồng sẽ xuất hiện tại đây khi được lưu sau khi rà soát.</p>
          <button type="button" onClick={() => onNavigate('ai-review')}>Tải hợp đồng lên</button>
        </section>
      )}

      <BottomNavigation
        activeDestination="contracts"
        enabledDestinations={['safe-room', 'contracts', 'account']}
        onNavigate={onNavigate}
      />
    </main>
  )
}
