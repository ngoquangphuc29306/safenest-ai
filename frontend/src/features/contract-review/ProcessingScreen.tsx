import type { ProcessingPreviewData, PreviewStepState, ReviewStatus } from './types'
import { DevPreviewNav, type PreviewScreenName } from './DevPreviewNav'

interface ProcessingScreenProps {
  preview: ProcessingPreviewData
  onBack: () => void
  onOpenPreview: (screen: PreviewScreenName) => void
}

const statusText: Record<ReviewStatus, string> = {
  queued: 'Đang chờ xử lý',
  processing: 'Đang xử lý',
  completed: 'Đã hoàn tất',
  needs_attention: 'Cần chú ý',
  failed: 'Không thể hoàn tất',
  cancelled: 'Đã hủy',
}

function StepIcon({ state }: { state: PreviewStepState }) {
  if (state === 'completed') {
    return <span className="review-step__icon review-step__icon--completed" aria-hidden="true">✓</span>
  }
  if (state === 'active') {
    return <span className="review-step__icon review-step__icon--active" aria-hidden="true"><span /></span>
  }
  if (state === 'failed') {
    return <span className="review-step__icon review-step__icon--failed" aria-hidden="true">!</span>
  }
  if (state === 'cancelled') {
    return <span className="review-step__icon review-step__icon--pending" aria-hidden="true">×</span>
  }
  return <span className="review-step__icon review-step__icon--pending" aria-hidden="true">⌛</span>
}

function stepStateLabel(state: PreviewStepState): string {
  if (state === 'completed') return 'Xong'
  if (state === 'active') return 'Đang xử lý'
  if (state === 'failed') return 'Lỗi'
  if (state === 'cancelled') return 'Đã hủy'
  return 'Chờ'
}

export default function ProcessingScreen({ preview, onBack, onOpenPreview }: ProcessingScreenProps) {
  const displaySteps = preview.status === 'queued'
    ? preview.steps.map((step) => ({ ...step, state: 'pending' as const, progressPercent: undefined }))
    : preview.steps

  return (
    <main className="review-flow-screen">
      <header className="review-flow-header">
        <button className="review-flow-header__back" type="button" onClick={onBack} aria-label="Quay lại màn hình tải lên">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg>
        </button>
        <h1>Tiến hành rà soát</h1>
        <span aria-hidden="true" />
      </header>

      <DevPreviewNav activeScreen="processing" onSelect={onOpenPreview} />

      <section className="review-flow-scroll" aria-label="Xem trước tiến trình rà soát">
        <article className="review-document-card">
          <span className="review-document-card__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M7 4H4v4m13-4h3v4M7 20H4v-4m13 4h3v-4M8 7h8v10H8zM10 10h4m-4 4h4" /></svg>
          </span>
          <span className="review-document-card__details">
            <strong title={preview.fileName}>{preview.fileName}</strong>
            <span>{preview.fileSummary}</span>
          </span>
          <span className="review-document-card__badge"><i aria-hidden="true" /> AI v3.2 Phân tích</span>
        </article>

        <section className="review-progress-card" aria-labelledby="review-progress-title">
          <h2 id="review-progress-title">Tiến trình rà soát pháp lý đa lớp</h2>
          <p className="review-progress-card__status" role="status">Trạng thái xem trước: {statusText[preview.status]}</p>
          {preview.statusMessage && <p className="review-progress-card__message">{preview.statusMessage}</p>}
          <ol className="review-steps">
            {displaySteps.map((step) => (
              <li className={`review-step review-step--${step.state}`} key={step.id}>
                <StepIcon state={step.state} />
                <div className="review-step__copy">
                  <strong>{step.title}</strong>
                  <span>{step.detail}</span>
                </div>
                <span className="review-step__state">
                  {step.state === 'active' && step.progressPercent !== undefined
                    ? `${step.progressPercent}%`
                    : stepStateLabel(step.state)}
                </span>
              </li>
            ))}
          </ol>
        </section>
      </section>

      <footer className="review-flow-footer review-processing-footer">
        <p className="review-processing-footer__privacy"><span aria-hidden="true">◆</span> Đây là màn hình xem trước phát triển; không có xử lý tài liệu thật.</p>
        <button className="review-processing-footer__primary" type="button" disabled>
          <span className="review-processing-footer__label">Xem báo cáo rủi ro &amp; Căn cứ pháp lý</span>
          <span className="review-processing-footer__arrow" aria-hidden="true">→</span>
        </button>
        <button className="review-processing-footer__secondary" type="button" onClick={onBack}>
          × Hủy và tải lại file khác
        </button>
      </footer>
    </main>
  )
}
