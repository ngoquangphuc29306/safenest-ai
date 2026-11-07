import type { FindingSeverity, ReportPreviewData } from './types'
import { DevPreviewNav, type PreviewScreenName } from './DevPreviewNav'

interface ReportScreenProps {
  preview: ReportPreviewData
  onBack: () => void
  onOpenPreview?: (screen: PreviewScreenName) => void
  onSavePreview?: () => void
  isSaved?: boolean
}

function severityClass(severity: FindingSeverity): string {
  return `report-finding__severity report-finding__severity--${severity}`
}

function SeverityIcon({ severity }: { severity: FindingSeverity }) {
  if (severity === 'high') {
    return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5 18 17H2z" /><path d="M10 7v4m0 2.5v.1" /></svg>
  }
  if (severity === 'medium') {
    return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 15.5 8 10l3 2.5 6-7" /><path d="M13 5.5h4v4" /></svg>
  }
  return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 3h12v14H4zM7 7h6M7 10h6M7 13h4" /></svg>
}

function ReportFinding({ finding }: { finding: ReportPreviewData['findings'][number] }) {
  if (finding.safeClause) {
    return (
      <article className="report-safe-clause">
        <div className="report-safe-clause__top">
          <span className="report-safe-clause__badge"><span aria-hidden="true">●</span> {finding.label}</span>
          <span className="report-safe-clause__clause">{finding.clause}</span>
        </div>
        <div className="report-safe-clause__body">
          <span className="report-safe-clause__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" /><path d="m7 3 1 3h8l1-3" /></svg>
          </span>
          <div><h3>{finding.explanationTitle}</h3><p>{finding.explanation}</p></div>
        </div>
      </article>
    )
  }

  return (
    <article className={`report-finding report-finding--${finding.severity}`}>
      <div className="report-finding__top">
        <span className={severityClass(finding.severity)}><SeverityIcon severity={finding.severity} />{finding.label}</span>
        <strong className="report-finding__clause">{finding.clause}</strong>
      </div>
      <section className="report-quote">
        <h3><span aria-hidden="true">❞</span> Trích đoạn hợp đồng gốc:</h3>
        <blockquote>{finding.quote}</blockquote>
      </section>
      <section className="report-explanation">
        <span className={`report-explanation__icon report-explanation__icon--${finding.severity}`} aria-hidden="true">
          <svg viewBox="0 0 24 24"><path d="M12 3 5 6v5c0 4.7 2.9 8.3 7 10 4.1-1.7 7-5.3 7-10V6z" /><path d="M12 8v5m0 3h.01" /></svg>
        </span>
        <div><h3>{finding.explanationTitle}</h3><p>{finding.explanation}</p></div>
      </section>
      {finding.legalBasis && (
        <section className="report-legal-basis">
          <h3><span aria-hidden="true">▤</span> Căn cứ pháp lý đối chiếu:</h3>
          <p>{finding.legalBasis}</p>
        </section>
      )}
    </article>
  )
}

export default function ReportScreen({ preview, onBack, onOpenPreview, onSavePreview, isSaved = false }: ReportScreenProps) {
  return (
    <main className="review-flow-screen review-report-screen">
      <header className="review-flow-header">
        <button className="review-flow-header__back" type="button" onClick={onBack} aria-label="Quay lại màn hình rà soát">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" /></svg>
        </button>
        <h1>Báo cáo chi tiết</h1>
        <span aria-hidden="true" />
      </header>

      {onOpenPreview && <DevPreviewNav activeScreen="report" onSelect={onOpenPreview} />}

      <section className="review-flow-scroll review-report-scroll" aria-label="Báo cáo xem trước">
        <article className="review-document-card review-report-document">
          <span className="review-report-document__icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M6 3h9l4 4v14H6z" /><path d="M14 3v5h5M8.5 12h8M8.5 15h8" /></svg>
            <b>PDF</b>
          </span>
          <span className="review-document-card__details"><strong title={preview.fileName}>{preview.fileName}</strong><span>Dữ liệu tệp minh họa</span></span>
          <button className="review-report-document__share" type="button" aria-label="Chia sẻ (chỉ xem trước)" disabled>
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="18" cy="5" r="2.5" /><circle cx="6" cy="12" r="2.5" /><circle cx="18" cy="19" r="2.5" /><path d="m8.3 10.8 7.4-4.5M8.3 13.2l7.4 4.5" /></svg>
          </button>
        </article>

        <div className="review-dev-disclaimer" role="note">DEV PREVIEW · {preview.previewDisclaimer}</div>

        <div className="review-report-section-title">
          <h2><span aria-hidden="true">⚒</span> Chi tiết điều khoản rà soát</h2>
          <span>Bộ luật Dân sự 2015</span>
        </div>

        <div className="report-findings">
          {preview.findings.map((finding) => <ReportFinding key={finding.id} finding={finding} />)}
        </div>
      </section>

      <footer className="review-flow-footer review-report-footer">
        <button type="button" className="review-report-footer__export" disabled>
          <span aria-hidden="true">▣</span> Xuất PDF
        </button>
        <button type="button" className="review-report-footer__save" disabled={isSaved || !onSavePreview} onClick={onSavePreview}>
          <span aria-hidden="true">▮</span> {isSaved ? 'Đã lưu vào Hợp đồng' : 'Lưu vào Hợp đồng'}
        </button>
      </footer>
    </main>
  )
}
