// Presentation-only helpers for the report screen (Task 7A). They never edit the report DTO: they derive what is shown.
import type { CoverageEntry, CoverageSummary } from './types'
import { outcomeLabel } from './reportText.ts'

// The backend appends "Cờ kiểm tra của AI: CODE_A, CODE_B." to limitations (report_bridge.TEXT_FLAGS). The codes are internal
// diagnostics; a few entries of that list are already readable reasons (retrieval failures) and are kept in plain words.
const FLAG_SENTENCE = /Cờ kiểm tra của AI:\s*([^.]*)\.?/g
const DIAGNOSTIC_CODE = /^[A-Z][A-Z0-9_]{0,63}$/

function withoutCodes(line: string): string {
  return line
    .replace(FLAG_SENTENCE, (_sentence, list: string) => {
      const readable = list.split(',').map((part) => part.trim()).filter((part) => part && !DIAGNOSTIC_CODE.test(part))
      return readable.length > 0 ? `Lưu ý của hệ thống: ${readable.join(', ')}.` : ''
    })
    .replace(/\s+/g, ' ')
    .trim()
}

/** The limitations a person reads: internal code lists removed, every other sentence kept in order, exact repeats shown once. */
export function userFacingLimitations(items: readonly string[]): string[] {
  return [...new Set(items.map(withoutCodes).filter((line) => line.length > 0))]
}

export const clauseLabel = (article: number | null | undefined) => (article === null || article === undefined ? 'Điều khoản không có số' : `Điều ${article}`)

export const findingLinkLabel = (article: number | null | undefined) =>
  article === null || article === undefined ? 'Xem phân tích điều khoản này' : `Xem phân tích Điều ${article}`

export const coverageDomId = (clauseId: string) => `report-coverage-${clauseId.replace(/[^A-Za-z0-9_-]/g, '_')}`

export const INCOMPLETE_BADGE = 'Chưa sàng lọc đầy đủ'
export const OCR_BADGE = 'Bản đọc OCR chưa chắc chắn'

/** Extra marks that can sit on top of any outcome; they are not outcomes of their own. */
export function coverageBadges(entry: CoverageEntry): string[] {
  return [
    ...(entry.completion === 'incomplete' ? [INCOMPLETE_BADGE] : []),
    ...(entry.source === 'ocr_uncertain' ? [OCR_BADGE] : []),
  ]
}

/** Outcomes partition the clauses (they add up to the clause count); marks overlap them and must not be added to that total. */
export function coverageSummaryGroups(summary: CoverageSummary) {
  return {
    outcomes: (['risk_accepted', 'risk_rejected', 'no_risk_selected', 'not_screened'] as const).map((key) => ({ key, label: outcomeLabel[key], count: summary[key] })),
    marks: [
      { key: 'incomplete', label: INCOMPLETE_BADGE, count: summary.incomplete_clauses },
      { key: 'ocr_uncertain', label: OCR_BADGE, count: summary.ocr_uncertain_clauses },
    ],
  }
}
