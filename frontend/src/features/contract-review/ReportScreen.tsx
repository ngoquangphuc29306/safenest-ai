import type { ReactNode } from 'react'
import { AlertCircle, AlertTriangle, ArrowLeft, BookmarkPlus, FileText, Info } from 'lucide-react'
import { passagesForFinding, unlinkedPassages } from '../../lib/api/referencePassages.ts'
import CoverageLedgerSection from './CoverageLedger'
import { focusCoverageEntry, focusFinding } from './reportNavigation.ts'
import ReferencePassages from './ReferencePassages'
import type { ContractReviewReport, CoverageEntry, Finding, FindingSeverity, ReferencePassage, ReviewResponse } from './types'
import { clauseLabel, userFacingLimitations } from './reportPresentation.ts'
import {
  AI_NOTICE,
  LEGACY_REPORT_NOTE,
  NO_FINDINGS_NOTE,
  NO_LEGAL_REFERENCES,
  categoryLabel,
  findingDomId,
  formatDateTime,
  inputQualityText,
  overallRiskText,
  quoteStatusLabel,
  reviewErrorText,
  reviewStatusDescription,
  reviewStatusLabel,
  safeHttpUrl,
  severityLabel,
} from './reportText'
import '../../components/ui/ui.css'
import './report.css'

interface ReportScreenProps {
  review: ReviewResponse
  /** Shown only when the caller knows the file name; the review DTO does not carry it. */
  fileName?: string
  /** Development-only banner; never set for real data. */
  devNotice?: string
  /** Development-only scenario controls. */
  devControls?: ReactNode
  onBack: () => void
  onSavePreview?: () => void
  isSaved?: boolean
}

function severityClass(severity: FindingSeverity): string {
  return `report-finding__severity report-finding__severity--${severity}`
}

function SeverityIcon({ severity }: { severity: FindingSeverity }) {
  if (severity === 'high') return <AlertTriangle aria-hidden="true" />
  if (severity === 'medium') return <AlertCircle aria-hidden="true" />
  return <Info aria-hidden="true" />
}

function TextList({ title, items, className = '' }: { title: string; items: string[]; className?: string }) {
  if (items.length === 0) return null
  return (
    <section className={`report-list ${className}`}>
      <h4>{title}</h4>
      <ul>{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul>
    </section>
  )
}

function ReportFinding({ finding, passages, coverage }: { finding: Finding; passages: readonly ReferencePassage[]; coverage?: CoverageEntry }) {
  const quote = finding.contract_quote
  const titleId = `${findingDomId(finding.finding_id)}-title`
  return (
    // tabIndex -1: the coverage list moves keyboard focus here, so screen readers announce the finding it jumped to.
    <article className={`report-finding report-finding--${finding.severity}`} id={findingDomId(finding.finding_id)} tabIndex={-1} aria-labelledby={titleId}>
      <div className="report-finding__top">
        <span className={severityClass(finding.severity)}><SeverityIcon severity={finding.severity} />{severityLabel[finding.severity]}</span>
        <strong className="report-finding__clause">{categoryLabel[finding.category]}</strong>
      </div>
      <h3 className="report-finding__title" id={titleId}>{finding.title}</h3>

      <section className="report-quote">
        <h4>
          Trích đoạn hợp đồng{quote.page ? ` (trang ${quote.page})` : ''}
          <span className={`report-chip report-chip--quote-${quote.quote_status}`}>{quoteStatusLabel[quote.quote_status]}</span>
        </h4>
        {quote.text ? <blockquote>{quote.text}</blockquote> : <p className="report-quote__none">Không có trích đoạn nguyên văn cho điểm này.</p>}
      </section>

      <section className="report-explanation">
        <h4>Giải thích của AI</h4>
        <p>{finding.explanation}</p>
      </section>

      <TextList title="Câu hỏi nên làm rõ" items={finding.recommended_questions} />
      <TextList title="Gợi ý hành động" items={finding.recommended_actions} />
      <TextList title="Giới hạn của điểm này" items={userFacingLimitations(finding.limitations)} className="report-list--limits" />

      <section className="report-legal-basis">
        <h4>Văn bản pháp luật được dẫn kèm</h4>
        {finding.legal_references.length === 0 ? (
          <p>{NO_LEGAL_REFERENCES}</p>
        ) : (
          <ul>
            {finding.legal_references.map((reference) => {
              const href = safeHttpUrl(reference.source_url)
              const label = `${reference.document_number}, Điều ${reference.article_number}${reference.clause_number ? `, khoản ${reference.clause_number}` : ''}`
              return (
                <li key={`${reference.legal_document_id}-${reference.article_number}-${reference.clause_number ?? ''}`}>
                  {href ? <a href={href} target="_blank" rel="noopener noreferrer">{label}</a> : label}
                  <small> · nguồn do hệ thống cung cấp, chưa được xác minh trong ứng dụng này</small>
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <ReferencePassages passages={passages} />

      {coverage && (
        <button className="report-finding__coverage-link" type="button" onClick={() => focusCoverageEntry(coverage.clause_id)}>
          Xem tình trạng kiểm tra {clauseLabel(coverage.article_number)}
        </button>
      )}
    </article>
  )
}

/** A table of contents for long reports: one entry per finding, in report order; each moves focus to its finding. */
function FindingsIndex({ findings }: { findings: Finding[] }) {
  return (
    <nav className="report-index" aria-label="Các điểm cần chú ý">
      <ol>
        {findings.map((finding) => (
          <li key={finding.finding_id}>
            <button type="button" onClick={() => focusFinding(finding.finding_id)}>
              <span className={severityClass(finding.severity)}><SeverityIcon severity={finding.severity} />{severityLabel[finding.severity]}</span>
              <span className="report-index__title">{finding.title}</span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  )
}

function ReportBody({ report }: { report: ContractReviewReport }) {
  const { overall_assessment: overall } = report
  const passages = report.schema_version === '1.1' ? report.reference_passages ?? [] : []
  const loose = unlinkedPassages(passages, report.findings.map((finding) => finding.finding_id))
  const limitations = userFacingLimitations(overall.limitations)
  const coverageByFinding = new Map(report.schema_version === '1.1'
    ? report.coverage.items.filter((entry) => entry.finding_id).map((entry) => [entry.finding_id as string, entry] as const)
    : [])
  return (
    <>
      <section className="report-summary" aria-labelledby="report-summary-title">
        <div className="review-report-section-title"><h2 id="report-summary-title">Tóm tắt</h2></div>
        <p>{report.document_summary}</p>
        <p>{overall.summary}</p>
        <p className="report-summary__risk">{overallRiskText[overall.overall_risk_level]}</p>
        <p className="report-summary__quality">{inputQualityText[report.input_quality]}</p>
        {limitations.length > 0 && (
          <section className="report-list report-list--limits">
            <h4>Giới hạn của báo cáo</h4>
            <ul>{limitations.map((limitation, index) => <li key={`${index}-${limitation}`}>{limitation}</li>)}</ul>
          </section>
        )}
      </section>

      <section aria-labelledby="report-findings-title">
        <div className="review-report-section-title">
          <h2 id="report-findings-title">Điểm cần chú ý</h2>
          <span>{report.findings.length}</span>
        </div>
        {report.findings.length > 1 && <FindingsIndex findings={report.findings} />}
        {report.findings.length > 0
          ? <div className="report-findings">{report.findings.map((finding) => <ReportFinding key={finding.finding_id} finding={finding} passages={passagesForFinding(passages, finding.finding_id)} coverage={coverageByFinding.get(finding.finding_id)} />)}</div>
          : <p className="report-note">{NO_FINDINGS_NOTE}</p>}
      </section>

      {loose.length > 0 && (
        <section className="report-loose-references" aria-label="Tài liệu tham khảo cho các điều khoản khác">
          <ReferencePassages passages={loose} showClause />
        </section>
      )}

      {report.schema_version === '1.1'
        ? <CoverageLedgerSection coverage={report.coverage} findings={report.findings} />
        : <p className="report-note" role="note">{LEGACY_REPORT_NOTE}</p>}

      <section className="report-disclaimer" aria-label="Lưu ý về kết quả">
        <p>{report.disclaimer}</p>
      </section>
    </>
  )
}

export default function ReportScreen({ review, fileName, devNotice, devControls, onBack, onSavePreview, isSaved = false }: ReportScreenProps) {
  const completedAt = formatDateTime(review.completed_at)
  const { report } = review

  return (
    <main className="review-flow-screen review-report-screen">
      <header className="review-flow-header">
        <button className="review-flow-header__back" type="button" onClick={onBack} aria-label="Quay lại">
          <ArrowLeft aria-hidden="true" />
        </button>
        <h1>Báo cáo chi tiết</h1>
        <span aria-hidden="true" />
      </header>

      {devControls}

      <section className="review-flow-scroll review-report-scroll" aria-label="Báo cáo rà soát">
        <article className="review-document-card">
          <span className="review-document-card__icon" aria-hidden="true"><FileText /></span>
          <span className="review-document-card__details">
            <strong title={fileName}>{fileName ?? 'Hợp đồng đã rà soát'}</strong>
            <span>{completedAt ? `Kết thúc lúc ${completedAt}` : reviewStatusLabel[review.status]}</span>
          </span>
        </article>

        {devNotice && <div className="review-dev-disclaimer" role="note">DEV PREVIEW · {devNotice}</div>}

        <section className={`report-outcome report-outcome--${review.status}`} aria-labelledby="report-outcome-title">
          <h2 id="report-outcome-title">{reviewStatusLabel[review.status]}</h2>
          <p>{reviewStatusDescription[review.status]}</p>
          {review.error_code && <p>{reviewErrorText[review.error_code]}</p>}
        </section>

        <section className="report-notice" role="note" aria-label="Lưu ý về AI">
          <p>{AI_NOTICE}</p>
        </section>

        {report ? <ReportBody report={report} /> : (
          <p className="report-note" role="status">
            {review.status === 'queued' || review.status === 'processing'
              ? 'Chưa có báo cáo vì rà soát chưa kết thúc.'
              : 'Không có báo cáo cho lần rà soát này.'}
          </p>
        )}
      </section>

      {/* Saving exists only for the development preview (a real review is already in the user's contract history), and a
          disabled "export" with no feature behind it is not shown. */}
      {onSavePreview && !isSaved && (
        <footer className="review-flow-footer">
          <button type="button" className="sn-button sn-button--primary" onClick={onSavePreview}>
            <BookmarkPlus aria-hidden="true" /> Lưu vào Hợp đồng
          </button>
        </footer>
      )}
    </main>
  )
}
