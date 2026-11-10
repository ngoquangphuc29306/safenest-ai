import { passageLocation, sourceHost } from '../../lib/api/referencePassages.ts'
import {
  REFERENCE_BADGE,
  REFERENCE_HEADING,
  REFERENCE_NOTE,
  REFERENCE_SOURCE_CHECKED,
  REFERENCE_STRUCTURE_PENDING,
  REFERENCE_TRUNCATED,
  formatDate,
  safeHttpUrl,
} from './reportText'
import type { ReferencePassage } from './types'

function Passage({ passage, showClause }: { passage: ReferencePassage; showClause: boolean }) {
  const location = passageLocation(passage)
  const href = safeHttpUrl(passage.source_url)
  const effective = formatDate(passage.effective_from)
  return (
    <li className="report-reference">
      <div className="report-reference__head">
        <strong>{passage.document_title}</strong>
        <span className="report-reference__number">{passage.document_type ? `${passage.document_type} ` : ''}{passage.document_number}</span>
      </div>
      <p className="report-reference__where">
        {[location, passage.article_heading && !passage.article_heading.startsWith(location ?? '\u0000') ? passage.article_heading : null]
          .filter(Boolean).join(' · ')}
        {showClause && passage.contract_article_number ? ` — liên quan đến Điều ${passage.contract_article_number} của hợp đồng` : ''}
      </p>
      <blockquote className="report-reference__excerpt">{passage.excerpt}</blockquote>
      <div className="report-reference__meta">
        <span className="report-chip report-chip--reference">{REFERENCE_BADGE}</span>
        <span className="report-chip">{REFERENCE_SOURCE_CHECKED}</span>
        {passage.structure_review_pending && <span className="report-chip report-chip--quote-uncertain">{REFERENCE_STRUCTURE_PENDING}</span>}
        {passage.excerpt_truncated && <span className="report-chip">{REFERENCE_TRUNCATED}</span>}
      </div>
      <p className="report-reference__source">
        {href
          ? <a href={href} target="_blank" rel="noopener noreferrer">Xem văn bản tại {sourceHost(passage)}</a>
          : <span>Nguồn: {passage.source_url}</span>}
        {effective && <small> · có hiệu lực từ {effective}</small>}
      </p>
    </li>
  )
}

/** Reference-only legal passages. Rendered nowhere as a citation, a verified basis or a conclusion about the contract. */
export default function ReferencePassages({ passages, showClause = false }: { passages: readonly ReferencePassage[]; showClause?: boolean }) {
  if (passages.length === 0) return null
  return (
    <section className="report-references" aria-label={REFERENCE_HEADING}>
      <h4>{REFERENCE_HEADING}</h4>
      <p className="report-references__note">{REFERENCE_NOTE}</p>
      <ul>{passages.map((passage) => <Passage key={passage.passage_id} passage={passage} showClause={showClause} />)}</ul>
    </section>
  )
}
