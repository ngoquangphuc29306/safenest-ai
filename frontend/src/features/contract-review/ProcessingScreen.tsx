import type { ReactNode } from 'react'
import type { ReviewLifecycle } from './types'
import { formatDateTime, hasReport, reviewErrorText, reviewStatusDescription, reviewStatusLabel } from './reportText'
import './report.css'

interface ProcessingScreenProps {
  /** The lifecycle fields the API returns. Provided by the caller; this screen never fetches or polls. */
  review: ReviewLifecycle
  /** Shown only when the caller knows the file name; the review DTO does not carry it. */
  fileName?: string
  /** Development-only banner; never set for real data. */
  devNotice?: string
  /** Development-only scenario controls. */
  devControls?: ReactNode
  /** Enabled only for `completed`/`needs_attention`, and only when the caller has the report. */
  onViewReport?: () => void
  onBack: () => void
}

function StatusMark({ status }: { status: ReviewLifecycle['status'] }) {
  if (status === 'completed' || status === 'needs_attention') return <span className={`review-status__mark review-status__mark--${status}`} aria-hidden="true">{status === 'completed' ? '✓' : '!'}</span>
  if (status === 'failed' || status === 'cancelled') return <span className={`review-status__mark review-status__mark--${status}`} aria-hidden="true">{status === 'failed' ? '!' : '×'}</span>
  return <span className={`review-status__mark review-status__mark--${status}`} aria-hidden="true"><i /></span>
}

export default function ProcessingScreen({ review, fileName, devNotice, devControls, onViewReport, onBack }: ProcessingScreenProps) {
  const inProgress = review.status === 'queued' || review.status === 'processing'
  const canViewReport = hasReport(review.status) && onViewReport !== undefined
  const times: Array<[string, string | null]> = [
    ['Tạo yêu cầu', formatDateTime(review.created_at)],
    ['Bắt đầu xử lý', formatDateTime(review.started_at)],
    ['Kết thúc', formatDateTime(review.completed_at)],
  ]

  return (
    <main className="review-flow-screen">
      <header className="review-flow-header">
        <button className="review-flow-header__back" type="button" onClick={onBack} aria-label="Quay lại">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg>
        </button>
        <h1>Trạng thái rà soát</h1>
        <span aria-hidden="true" />
      </header>

      {devControls}

      <section className="review-flow-scroll" aria-label="Trạng thái rà soát hợp đồng">
        <article className="review-document-card">
          <span className="review-document-card__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M7 4H4v4m13-4h3v4M7 20H4v-4m13 4h3v-4M8 7h8v10H8zM10 10h4m-4 4h4" /></svg>
          </span>
          <span className="review-document-card__details">
            <strong title={fileName}>{fileName ?? 'Hợp đồng đang rà soát'}</strong>
          </span>
        </article>

        {devNotice && <div className="review-dev-disclaimer" role="note">DEV PREVIEW · {devNotice}</div>}

        <section className={`review-status review-status--${review.status}`} aria-busy={inProgress} aria-labelledby="review-status-title">
          <div className="review-status__head" role="status">
            <StatusMark status={review.status} />
            <h2 id="review-status-title">{reviewStatusLabel[review.status]}</h2>
          </div>
          <p>{reviewStatusDescription[review.status]}</p>
          {review.error_code && <p className="review-status__error">{reviewErrorText[review.error_code]}</p>}
          <dl className="review-status__times">
            {times.filter(([, value]) => value !== null).map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
            ))}
          </dl>
        </section>
      </section>

      <footer className="review-flow-footer review-processing-footer">
        <button className="review-processing-footer__primary" type="button" disabled={!canViewReport} onClick={onViewReport}>
          <span className="review-processing-footer__label">Xem báo cáo</span>
          <span className="review-processing-footer__arrow" aria-hidden="true">→</span>
        </button>
        <button className="review-processing-footer__secondary" type="button" onClick={onBack}>
          {inProgress ? 'Quay lại' : 'Chọn tệp khác'}
        </button>
      </footer>
    </main>
  )
}
