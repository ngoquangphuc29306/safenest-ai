// Backend DTOs for the contract-review lifecycle. Source of truth: docs/api/schemas/backend-mvp.openapi.json
// (`VersionedContractReviewResponse`, `ContractReviewReport`, `ContractReviewReportV1_1`, `CoverageLedger`) and
// docs/api/API_CONTRACT.md. These are NOT development fixtures: mock data lives in `devPreviewData.ts` only.

export type ReviewStatus = 'queued' | 'processing' | 'completed' | 'needs_attention' | 'failed' | 'cancelled'

/** `queued` also covers the backend's internal retry wait; the API does not expose it separately. */
export const REVIEW_STATUSES: readonly ReviewStatus[] = ['queued', 'processing', 'completed', 'needs_attention', 'failed', 'cancelled']

export type ReviewErrorCode =
  | 'DOCUMENT_UNREADABLE'
  | 'SCHEMA_VALIDATION_FAILED'
  | 'LLM_TIMEOUT'
  | 'PIPELINE_ERROR'
  | 'REVIEW_CANCELLED'

export type InputQuality = 'acceptable' | 'degraded' | 'unreadable'
export type OverallRiskLevel = 'high' | 'medium' | 'low' | 'undetermined'
export type FindingSeverity = 'high' | 'medium' | 'low' | 'informational'
export type FindingCategory =
  | 'deposit'
  | 'termination'
  | 'rent_and_fees'
  | 'repair_and_damages'
  | 'party_obligations'
  | 'contract_term'
  | 'unusual_clause'
  | 'other'
export type QuoteStatus = 'verified' | 'uncertain' | 'unavailable'

export interface ContractQuote {
  text: string | null
  /** One-based page of the extracted text. */
  page?: number | null
  quote_status: QuoteStatus
}

/** Supplied by the backend only; the MVP report never contains any (`legal_references` is always empty). */
export interface LegalReference {
  legal_document_id: string
  document_number: string
  article_number: string
  clause_number: string | null
  source_url: string
  corpus_version: string
}

export interface Finding {
  finding_id: string
  category: FindingCategory
  severity: FindingSeverity
  title: string
  contract_quote: ContractQuote
  explanation: string
  legal_references: LegalReference[]
  recommended_questions: string[]
  recommended_actions: string[]
  limitations: string[]
}

export interface OverallAssessment {
  summary: string
  overall_risk_level: OverallRiskLevel
  limitations: string[]
}

// --- Coverage Ledger (report schema 1.1 only) -------------------------------------------------------------------

export type CoverageOutcome = 'risk_accepted' | 'risk_rejected' | 'no_risk_selected' | 'not_screened'
export type CoverageCompletion = 'complete' | 'incomplete'
export type CoverageReason =
  | 'no_reasoner'
  | 'source_blocked'
  | 'budget_exhausted'
  | 'provider_error'
  | 'unit_too_long'
  | 'items_rejected'
  | 'no_selectable_text'
  | 'not_recorded'
  | 'presentation_excluded'
export type CoverageSource = 'clear' | 'ocr_uncertain'
export type CoverageQuoteScope = 'clause' | 'first_segment' | 'none'
export type PreambleClass = 'none' | 'title_only' | 'party_details' | 'substantive' | 'unclassified'

/** One source segment, in block coordinates (traceability) and page-string coordinates. */
export interface CoverageSpan {
  page: number
  page_start: number
  page_end: number
  block_index: number
  block_start: number
  block_end: number
}

export interface CoverageQuote {
  text: string
  page?: number | null
  quote_status: QuoteStatus
}

export interface CoverageEntry {
  clause_id: string
  article_number?: number | null
  segments: CoverageSpan[]
  outcome: CoverageOutcome
  completion: CoverageCompletion
  incomplete_reasons?: CoverageReason[]
  source: CoverageSource
  /** The `finding_id` of the linked finding; only `risk_accepted` entries carry one. */
  finding_id?: string | null
  quote?: CoverageQuote | null
  quote_scope?: CoverageQuoteScope
}

export interface CoveragePreamble {
  classification: PreambleClass
  pages: number
  end_page_offset: number
  analysed?: false
}

export interface CoverageExtraction {
  pages: number
  clauses_extracted: number
  structure: 'article_headings' | 'no_article_headings'
  uncertain_spans: number
  numbering_gap_count: number
  numbering_gaps?: number[]
  preamble: CoveragePreamble
}

export interface CoverageSummary {
  risk_accepted: number
  risk_rejected: number
  no_risk_selected: number
  not_screened: number
  incomplete_clauses: number
  ocr_uncertain_clauses: number
}

export interface CoverageLedger {
  ledger_version?: '1'
  scope?: 'extracted_clauses'
  legal_verification?: 'not_performed'
  extraction: CoverageExtraction
  summary: CoverageSummary
  items: CoverageEntry[]
}

// --- Report and review response ----------------------------------------------------------------------------------

interface ReportCommon {
  corpus_version: string
  input_quality: InputQuality
  document_summary: string
  findings: Finding[]
  overall_assessment: OverallAssessment
  disclaimer: string
}

export interface ContractReviewReportV1_0 extends ReportCommon {
  schema_version: '1.0'
}

/**
 * A legal passage the system found for a contract clause, shown as REFERENCE ONLY. Every field comes from stored legal-corpus
 * metadata; `applicability` is always `not_verified` (never a verified legal basis, never a conclusion about the contract).
 */
export interface ReferencePassage {
  passage_id: string
  /** The finding of the contract clause it was found for; null when that clause has no finding. */
  finding_id: string | null
  contract_article_number: number | null
  document_number: string
  document_title: string
  document_type: string | null
  article_number: string | null
  clause_number: string | null
  point_label: string | null
  article_heading: string | null
  excerpt: string
  excerpt_truncated: boolean
  source_url: string
  effective_from: string | null
  corpus_version: string
  source_check: 'source_snapshot_checked'
  applicability: 'not_verified'
  structure_review_pending: boolean
}

export interface ContractReviewReportV1_1 extends ReportCommon {
  schema_version: '1.1'
  coverage: CoverageLedger
  /** Additive and optional: reports stored before it existed do not have it. Never the same thing as `legal_references`. */
  reference_passages?: ReferencePassage[]
}

/** Discriminated by `schema_version`, exactly like the OpenAPI `oneOf` + discriminator. */
export type ContractReviewReport = ContractReviewReportV1_0 | ContractReviewReportV1_1

/** `GET /api/v1/reviews/{review_id}` (`VersionedContractReviewResponse`). `report` is null until a report exists. */
export interface ReviewResponse {
  review_id: string
  contract_id: string
  status: ReviewStatus
  error_code: ReviewErrorCode | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  report: ContractReviewReport | null
}

/** The lifecycle fields of a review; what the processing screen needs (no report). */
export type ReviewLifecycle = Pick<ReviewResponse, 'status' | 'error_code' | 'created_at' | 'started_at' | 'completed_at'>

/**
 * Transitional alias: `App.tsx` still names the development report this way. It is the SAME backend DTO, never a
 * separate mock shape. Remove together with that import when the API client lands (P0-4).
 */
export type ReportPreviewData = ReviewResponse
