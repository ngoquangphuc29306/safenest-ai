import type { ReportPreviewData } from '../contract-review/types'

export type AuditPreviewStatus = 'moderate_risk' | 'safe' | 'unavailable'

/** Frontend-only record shape; it is not a backend API contract. */
export interface SavedContractRecord {
  id: string
  fileName: string
  fileSizeLabel?: string
  savedAt: string
  pageCount?: number
  auditStatus?: AuditPreviewStatus
  auditStatusLabel?: string
  auditSummary?: string
  /** Illustrative only; widths are not real scores or processing progress. */
  previewBarWidth?: number
  previewReport?: ReportPreviewData
}
