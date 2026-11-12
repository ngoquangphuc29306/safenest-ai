import { useEffect, useRef, type ReactNode } from 'react'
import { AlertTriangle, ArrowLeft, ArrowRight, Check, FileText, X } from 'lucide-react'
import type { ReviewLifecycle } from './types'
import { formatDateTime, hasReport, reviewErrorText, reviewStatusDescription, reviewStatusLabel } from './reportText'
import '../../components/ui/ui.css'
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
  const icon = status === 'completed' ? <Check />
    : status === 'needs_attention' || status === 'failed' ? <AlertTriangle />
      : status === 'cancelled' ? <X />
        : <i />
  return <span className={`review-status__mark review-status__mark--${status}`} aria-hidden="true">{icon}</span>
}

export default function ProcessingScreen({ review, fileName, devNotice, devControls, onViewReport, onBack }: ProcessingScreenProps) {
  const inProgress = review.status === 'queued' || review.status === 'processing'
  // Arriving from the upload screen unmounts the focused control: give focus to this screen's title, never steal it otherwise.
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    if (document.activeElement === null || document.activeElement === document.body) titleRef.current?.focus()
  }, [])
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
          <ArrowLeft aria-hidden="true" />
        </button>
        <h1 ref={titleRef} tabIndex={-1}>Trạng thái rà soát</h1>
        <span aria-hidden="true" />
      </header>

      {devControls}

      <section className="review-flow-scroll" aria-label="Trạng thái rà soát hợp đồng">
        <article className="review-document-card">
          <span className="review-document-card__icon" aria-hidden="true"><FileText /></span>
          <span className="review-document-card__details">
            <strong>{fileName ?? 'Hợp đồng đang rà soát'}</strong>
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
        {inProgress && <p className="review-processing-footer__note">Rà soát vẫn tiếp tục trên máy chủ khi bạn rời màn hình này. Bạn có thể mở lại từ mục Hợp đồng.</p>}
        {canViewReport && (
          <button className="sn-button sn-button--primary" type="button" onClick={onViewReport}>
            Xem báo cáo <ArrowRight aria-hidden="true" />
          </button>
        )}
        <button className={`sn-button ${canViewReport || inProgress ? 'sn-button--secondary' : 'sn-button--primary'}`} type="button" onClick={onBack}>
          {inProgress ? 'Rời màn hình này' : 'Chọn tệp khác'}
        </button>
      </footer>
    </main>
  )
}
