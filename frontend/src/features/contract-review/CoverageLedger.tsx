import type { CoverageEntry, CoverageLedger, Finding } from './types'
import { clauseLabel, coverageBadges, coverageDomId, coverageSummaryGroups, findingLinkLabel } from './reportPresentation.ts'
import { focusFinding } from './reportNavigation.ts'
import {
  COVERAGE_SCOPE,
  LEGAL_VERIFICATION_NOT_PERFORMED,
  outcomeDescription,
  outcomeLabel,
  preambleText,
  quoteScopeLabel,
  quoteStatusLabel,
  reasonText,
  segmentPages,
} from './reportText'

function CoverageItem({ entry, findings }: { entry: CoverageEntry; findings: Finding[] }) {
  const reasons = entry.incomplete_reasons ?? []
  const pages = segmentPages(entry.segments)
  const linked = entry.finding_id ? findings.find((finding) => finding.finding_id === entry.finding_id) : undefined
  const scope = entry.quote_scope ?? 'none'
  const badges = coverageBadges(entry)

  return (
    <li className={`report-coverage__item report-coverage__item--${entry.outcome}`}>
      <details id={coverageDomId(entry.clause_id)} className="report-coverage__details">
        <summary className="report-coverage__item-head">
          <span className="report-coverage__clause">{clauseLabel(entry.article_number)}</span>
          <span className="report-coverage__chips">
            <span className={`report-chip report-chip--${entry.outcome}`}>{outcomeLabel[entry.outcome]}</span>
            {badges.map((badge) => <span key={badge} className="report-chip report-chip--mark">{badge}</span>)}
          </span>
        </summary>

        <div className="report-coverage__body">
          {pages.length > 0 && <p className="report-coverage__pages">{pages.length === 1 ? `Trang ${pages[0]}` : `Các trang ${pages.join(', ')}`}</p>}
          <p>{outcomeDescription[entry.outcome]}</p>

          {entry.completion === 'incomplete' && (
            <div className="report-coverage__incomplete">
              <strong>Chưa sàng lọc đầy đủ</strong>
              {reasons.length > 0 && <ul>{reasons.map((reason) => <li key={reason}>{reasonText[reason]}</li>)}</ul>}
            </div>
          )}

          {entry.source === 'ocr_uncertain' && (
            <p className="report-coverage__uncertain" role="note">Bản đọc OCR của điều khoản này có thể chưa chính xác (đánh dấu theo trang). Hãy đối chiếu với hợp đồng gốc.</p>
          )}

          {entry.quote && (
            <figure className="report-coverage__quote">
              <figcaption>
                {quoteScopeLabel[scope]}
                {entry.quote.page ? ` · trang ${entry.quote.page}` : ''}
                <span className={`report-chip report-chip--quote-${entry.quote.quote_status}`}>{quoteStatusLabel[entry.quote.quote_status]}</span>
              </figcaption>
              <blockquote>{entry.quote.text}</blockquote>
            </figure>
          )}

          {entry.finding_id && (
            linked
              ? (
                <button className="report-coverage__link" type="button" onClick={() => focusFinding(linked.finding_id)} aria-describedby={`${coverageDomId(entry.clause_id)}-link-note`}>
                  {findingLinkLabel(entry.article_number)}
                </button>
              )
              : <p className="report-coverage__uncertain" role="note">Điều khoản này tham chiếu một điểm cần chú ý không có trong báo cáo.</p>
          )}
          {linked && <p className="report-coverage__link-note" id={`${coverageDomId(entry.clause_id)}-link-note`}>Phân tích chi tiết nằm ở phần “Điểm cần chú ý”: {linked.title}</p>}
        </div>
      </details>
    </li>
  )
}

export default function CoverageLedgerSection({ coverage, findings }: { coverage: CoverageLedger; findings: Finding[] }) {
  const { extraction, summary, items } = coverage
  const gaps = extraction.numbering_gaps ?? []
  const hiddenGaps = Math.max(0, extraction.numbering_gap_count - gaps.length)
  const groups = coverageSummaryGroups(summary)

  return (
    <section className="report-coverage" aria-labelledby="report-coverage-title">
      <div className="review-report-section-title">
        <h2 id="report-coverage-title">Tình trạng kiểm tra các điều khoản</h2>
      </div>
      <p className="report-coverage__intro">Đây là danh sách kiểm tra của từng điều khoản, không phải một lượt phân tích AI khác. Điều khoản có điểm cần làm rõ cũng có phân tích chi tiết ở phần “Điểm cần chú ý” phía trên.</p>
      <p className="report-coverage__scope">{COVERAGE_SCOPE}</p>
      <p className="report-coverage__scope">{LEGAL_VERIFICATION_NOT_PERFORMED}</p>

      <dl className="report-coverage__summary" aria-label="Kết quả theo điều khoản">
        {groups.outcomes.map((item) => <div key={item.key}><dt>{item.label}</dt><dd>{item.count}</dd></div>)}
      </dl>
      <p className="report-coverage__marks-note">Đánh dấu thêm (một điều khoản có thể vừa thuộc một nhóm trên vừa có đánh dấu này):</p>
      <dl className="report-coverage__summary report-coverage__summary--marks" aria-label="Đánh dấu thêm">
        {groups.marks.map((item) => <div key={item.key}><dt>{item.label}</dt><dd>{item.count}</dd></div>)}
      </dl>

      <div className="report-coverage__extraction">
        <h3>Thông tin trích xuất</h3>
        <ul>
          <li>{extraction.pages} trang · {extraction.clauses_extracted} điều khoản được tách ra</li>
          <li>{extraction.structure === 'article_headings' ? 'Nhận diện được tiêu đề “Điều”.' : 'Không nhận diện được tiêu đề “Điều”; cách tách điều khoản có thể không chính xác.'}</li>
          {extraction.numbering_gap_count > 0 && (
            <li>
              Thiếu số điều trong chuỗi đánh số{gaps.length > 0 ? `: ${gaps.join(', ')}` : ''}
              {hiddenGaps > 0 ? ` và ${hiddenGaps} chỗ khác` : ''}. Có thể điều khoản đã bị bỏ sót khi đọc.
            </li>
          )}
          {extraction.uncertain_spans > 0 && <li>Có {extraction.uncertain_spans} vùng chữ mà OCR không chắc chắn.</li>}
          <li>{preambleText[extraction.preamble.classification]}</li>
        </ul>
      </div>

      {items.length > 0 ? (
        <ol className="report-coverage__items" aria-label="Từng điều khoản đã tách">
          {items.map((entry) => <CoverageItem key={entry.clause_id} entry={entry} findings={findings} />)}
        </ol>
      ) : (
        <p className="report-coverage__scope">Không có điều khoản nào được tách ra từ văn bản đã đọc.</p>
      )}
    </section>
  )
}
