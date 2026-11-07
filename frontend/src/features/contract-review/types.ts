export type ReviewStatus =
  | 'queued'
  | 'processing'
  | 'completed'
  | 'needs_attention'
  | 'failed'
  | 'cancelled'

export type PreviewStepState = 'completed' | 'active' | 'pending' | 'failed' | 'cancelled'

export interface PreviewStep {
  id: string
  title: string
  detail: string
  state: PreviewStepState
  progressPercent?: number
}

export interface ProcessingPreviewData {
  fileName: string
  fileSummary: string
  status: ReviewStatus
  steps: PreviewStep[]
  statusMessage?: string
}

export type FindingSeverity = 'high' | 'medium' | 'low' | 'informational'

export interface ReportPreviewFinding {
  id: string
  severity: FindingSeverity
  label: string
  clause: string
  quote: string
  explanationTitle: string
  explanation: string
  legalBasis?: string
  safeClause?: boolean
}

export interface ReportPreviewData {
  fileName: string
  findings: ReportPreviewFinding[]
  previewDisclaimer: string
}

export interface DevReviewPreview {
  processing: ProcessingPreviewData
  report: ReportPreviewData
}
