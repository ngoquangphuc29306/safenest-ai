// Reference passages of a schema 1.1 report (`reference_passages`, additive and optional; backend `ReferencePassage`).
// They are REFERENCE material found for a clause, never a verified legal basis: a passage that does not look exactly like the
// backend contract (including `applicability: not_verified` and an https link) is dropped here, not repaired or relabelled.
//
// Note: relative imports in `src/lib` carry the `.ts` extension so `frontend/tests` can run them with `node --test`.
import type { ReferencePassage } from '../../features/contract-review/types.ts'

export const MAX_REFERENCE_PASSAGES = 15
const PASSAGE_ID = /^ref-[0-9]{1,3}$/
const DATE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null
}

const text = (value: unknown, max: number): string | null =>
  typeof value === 'string' && value.trim() !== '' && value.length <= max ? value : null

/** null/absent -> null; a valid string -> itself; present but invalid -> undefined. */
function optionalText(value: unknown, max: number): string | null | undefined {
  if (value === null || value === undefined) return null
  return text(value, max) ?? undefined
}

function httpsHref(value: unknown): string | null {
  if (typeof value !== 'string') return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && url.hostname !== '' ? url.href : null
  } catch {
    return null
  }
}

function parseOne(raw: unknown): ReferencePassage | null {
  const r = record(raw)
  if (!r) return null
  const id = text(r.passage_id, 20)
  const number = text(r.document_number, 100)
  const title = text(r.document_title, 300)
  const excerpt = text(r.excerpt, 1500)
  const href = httpsHref(r.source_url)
  const corpus = text(r.corpus_version, 200)
  const documentType = optionalText(r.document_type, 60)
  const article = optionalText(r.article_number, 20)
  const clause = optionalText(r.clause_number, 20)
  const point = optionalText(r.point_label, 20)
  const heading = optionalText(r.article_heading, 300)
  const findingId = optionalText(r.finding_id, 64)
  const effective = r.effective_from === null || r.effective_from === undefined ? null : r.effective_from
  const articleNo = r.contract_article_number === null || r.contract_article_number === undefined ? null : r.contract_article_number
  if (
    !id || !PASSAGE_ID.test(id) || !number || !title || !excerpt || !href || !corpus
    || documentType === undefined || article === undefined || clause === undefined || point === undefined
    || heading === undefined || findingId === undefined
    || (effective !== null && (typeof effective !== 'string' || !DATE.test(effective)))
    || (articleNo !== null && (typeof articleNo !== 'number' || !Number.isInteger(articleNo) || articleNo < 1))
    || typeof r.excerpt_truncated !== 'boolean' || typeof r.structure_review_pending !== 'boolean'
    || r.applicability !== 'not_verified' || r.source_check !== 'source_snapshot_checked'
  ) return null
  return {
    passage_id: id, finding_id: findingId, contract_article_number: articleNo as number | null, document_number: number,
    document_title: title, document_type: documentType, article_number: article, clause_number: clause, point_label: point,
    article_heading: heading, excerpt, excerpt_truncated: r.excerpt_truncated, source_url: href,
    effective_from: effective as string | null, corpus_version: corpus, source_check: 'source_snapshot_checked',
    applicability: 'not_verified', structure_review_pending: r.structure_review_pending,
  }
}

/** Absent or malformed -> []. Invalid items are dropped one by one so a bad extra never hides the whole report. */
export function parseReferencePassages(value: unknown): ReferencePassage[] {
  if (!Array.isArray(value)) return []
  const seen = new Set<string>()
  const out: ReferencePassage[] = []
  for (const raw of value.slice(0, MAX_REFERENCE_PASSAGES)) {
    const passage = parseOne(raw)
    if (passage && !seen.has(passage.passage_id)) {
      seen.add(passage.passage_id)
      out.push(passage)
    }
  }
  return out
}

export const passagesForFinding = (passages: readonly ReferencePassage[], findingId: string): ReferencePassage[] =>
  passages.filter((passage) => passage.finding_id === findingId)

/** Passages whose clause has no finding in this report. */
export const unlinkedPassages = (passages: readonly ReferencePassage[], findingIds: readonly string[]): ReferencePassage[] =>
  passages.filter((passage) => passage.finding_id === null || !findingIds.includes(passage.finding_id))

/** "Điều 172, khoản 2, điểm b" from stored identifiers only; null when the passage has no article number. */
export function passageLocation(passage: ReferencePassage): string | null {
  if (!passage.article_number) return null
  return [`Điều ${passage.article_number}`, passage.clause_number ? `khoản ${passage.clause_number}` : null,
    passage.point_label ? `điểm ${passage.point_label}` : null].filter(Boolean).join(', ')
}

export const sourceHost = (passage: ReferencePassage): string => new URL(passage.source_url).hostname
