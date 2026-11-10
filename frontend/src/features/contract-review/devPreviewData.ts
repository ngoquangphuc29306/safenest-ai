// DEVELOPMENT FIXTURES ONLY (synthetic, no private data). Every scenario is a full backend DTO (`ReviewResponse`), derived
// from the canonical example in docs/api/examples/review-v1.1.synthetic.json. Loaded only through a DEV-guarded dynamic
// import; production code must never import this module statically.
import { canonicalV11Example } from './devCanonicalExample'
import { devReferencePassages } from './devReferencePassages'
import type {
  ContractReviewReportV1_0,
  ContractReviewReportV1_1,
  CoverageEntry,
  CoverageSpan,
  CoverageSummary,
  ReviewErrorCode,
  ReviewResponse,
  ReviewStatus,
} from './types'

export interface DevReviewScenario {
  id: string
  label: string
  fileName: string
  review: ReviewResponse
}

const FILE_NAME = 'Hop_dong_mau_tong_hop.pdf'
const canonical = canonicalV11Example.report
if (canonical === null || canonical.schema_version !== '1.1') throw new Error('The canonical example must be a schema 1.1 report')

function span(page: number, start: number, end: number, block: number): CoverageSpan {
  return { page, page_start: start, page_end: end, block_index: block, block_start: 0, block_end: end - start }
}

function summarize(items: CoverageEntry[]): CoverageSummary {
  const count = (outcome: CoverageEntry['outcome']) => items.filter((item) => item.outcome === outcome).length
  return {
    risk_accepted: count('risk_accepted'),
    risk_rejected: count('risk_rejected'),
    no_risk_selected: count('no_risk_selected'),
    not_screened: count('not_screened'),
    incomplete_clauses: items.filter((item) => item.completion === 'incomplete').length,
    ocr_uncertain_clauses: items.filter((item) => item.source === 'ocr_uncertain').length,
  }
}

function review(status: ReviewStatus, report: ReviewResponse['report'], errorCode: ReviewErrorCode | null = null): ReviewResponse {
  const finished = report !== null || status === 'failed' || status === 'cancelled'
  return {
    review_id: canonicalV11Example.review_id,
    contract_id: canonicalV11Example.contract_id,
    status,
    error_code: errorCode,
    created_at: canonicalV11Example.created_at,
    started_at: status === 'queued' ? null : canonicalV11Example.started_at,
    completed_at: finished ? canonicalV11Example.completed_at : null,
    report,
  }
}

function v11(overrides: Partial<ContractReviewReportV1_1>): ContractReviewReportV1_1 {
  return { ...canonical as ContractReviewReportV1_1, ...overrides }
}

const v10: ContractReviewReportV1_0 = {
  schema_version: '1.0',
  corpus_version: canonical.corpus_version,
  input_quality: canonical.input_quality,
  document_summary: canonical.document_summary,
  findings: canonical.findings,
  overall_assessment: { ...canonical.overall_assessment, limitations: canonical.overall_assessment.limitations.slice(0, 3) },
  disclaimer: canonical.disclaimer,
}

const noRiskItems: CoverageEntry[] = [1, 2, 3].map((number) => ({
  clause_id: `synthetic-clause-${number}`,
  article_number: number,
  segments: [span(1, number * 100, number * 100 + 80, number)],
  outcome: 'no_risk_selected',
  completion: 'complete',
  incomplete_reasons: [],
  source: 'clear',
  quote: null,
  quote_scope: 'none',
  finding_id: null,
}))

const notScreenedItems: CoverageEntry[] = [
  noRiskItems[0],
  {
    clause_id: 'synthetic-clause-2', article_number: 2, segments: [span(1, 200, 280, 2)], outcome: 'not_screened', completion: 'incomplete',
    incomplete_reasons: ['budget_exhausted'], source: 'clear', finding_id: null, quote_scope: 'clause',
    quote: { text: 'Điều 2. Thời hạn: Hợp đồng có hiệu lực trong 12 tháng kể từ ngày ký.', page: 1, quote_status: 'verified' },
  },
  {
    clause_id: 'synthetic-clause-3', article_number: 3, segments: [span(1, 300, 380, 3)], outcome: 'not_screened', completion: 'incomplete',
    incomplete_reasons: ['provider_error', 'unit_too_long'], source: 'clear', finding_id: null, quote_scope: 'first_segment',
    quote: { text: 'Điều 3. Quyền và nghĩa vụ: Bên B giữ gìn phòng và các thiết bị trong phòng…', page: 1, quote_status: 'uncertain' },
  },
]

const firstFinding = canonical.findings[0]
const ocrItems: CoverageEntry[] = [
  {
    clause_id: 'synthetic-clause-1', article_number: 1, segments: [span(2, 40, 140, 1)], outcome: 'risk_accepted', completion: 'complete',
    incomplete_reasons: [], source: 'ocr_uncertain', finding_id: firstFinding.finding_id, quote_scope: 'clause',
    quote: { text: 'Điều 1. Tiền thuê: Bên B trả 3.000.000 đồng mỗi tháng, Bên A có quyền điều chỉnh bất cứ lúc nào.', page: 2, quote_status: 'uncertain' },
  },
  {
    clause_id: 'synthetic-clause-2', article_number: 2, segments: [span(2, 150, 230, 2)], outcome: 'no_risk_selected', completion: 'complete',
    incomplete_reasons: [], source: 'ocr_uncertain', finding_id: null, quote_scope: 'clause',
    quote: { text: 'Điều 2. Thanh toán: Tiền thuê được trả vào ngày 5 hằng tháng.', page: 2, quote_status: 'uncertain' },
  },
]

const lifecycle = (status: ReviewStatus, errorCode: ReviewErrorCode | null = null) => review(status, null, errorCode)

export const devScenarios: DevReviewScenario[] = [
  { id: 'v11-needs-attention', label: 'v1.1 · cần xem kỹ (mẫu chuẩn Case B)', fileName: FILE_NAME, review: canonicalV11Example },
  { id: 'v10-completed', label: 'v1.0 · không có Coverage Ledger', fileName: FILE_NAME, review: review('completed', v10) },
  {
    id: 'v11-no-risk-selected', label: 'v1.1 · không chọn điểm rủi ro nào', fileName: FILE_NAME,
    review: review('completed', v11({
      findings: [],
      document_summary: 'AI đã sàng lọc 3 điều khoản của hợp đồng mẫu; không có điểm nào được chọn để nhắc.',
      input_quality: 'acceptable',
      overall_assessment: {
        summary: 'AI không ghi nhận điểm cần chú ý theo danh mục hiện có. Điều này không có nghĩa là hợp đồng an toàn hoặc hợp pháp.',
        overall_risk_level: 'undetermined',
        limitations: canonical.overall_assessment.limitations.slice(0, 3),
      },
      coverage: { ...canonical.coverage, extraction: { ...canonical.coverage.extraction, clauses_extracted: 3 }, items: noRiskItems, summary: summarize(noRiskItems) },
    })),
  },
  {
    id: 'v11-not-screened', label: 'v1.1 · điều khoản chưa được sàng lọc', fileName: FILE_NAME,
    review: review('needs_attention', v11({
      findings: [],
      document_summary: 'AI đã tách 3 điều khoản của hợp đồng mẫu; 2 điều khoản chưa được sàng lọc.',
      input_quality: 'acceptable',
      overall_assessment: {
        summary: 'Kết quả sàng lọc chưa đầy đủ: 2 trong 3 điều khoản chưa được sàng lọc, nên chưa có kết luận về các điều khoản đó.',
        overall_risk_level: 'undetermined',
        limitations: canonical.overall_assessment.limitations.slice(0, 3),
      },
      coverage: { ...canonical.coverage, extraction: { ...canonical.coverage.extraction, clauses_extracted: 3 }, items: notScreenedItems, summary: summarize(notScreenedItems) },
    })),
  },
  {
    id: 'v11-ocr-uncertain', label: 'v1.1 · bản đọc OCR không chắc chắn', fileName: FILE_NAME,
    review: review('needs_attention', v11({
      findings: [{ ...firstFinding, contract_quote: { ...firstFinding.contract_quote, page: 2, quote_status: 'uncertain' } }],
      document_summary: 'AI đã sàng lọc 2 điều khoản của hợp đồng mẫu; bản đọc OCR có vùng không chắc chắn.',
      input_quality: 'degraded',
      coverage: {
        ...canonical.coverage,
        extraction: { ...canonical.coverage.extraction, pages: 2, clauses_extracted: 2, uncertain_spans: 2 },
        items: ocrItems,
        summary: summarize(ocrItems),
      },
    })),
  },
  {
    // The MVP backend never returns legal references. This placeholder (obviously fake identifiers) exists only to exercise
    // the rendering of references when a future backend does supply them, including an unsafe URL.
    id: 'v11-legal-reference-supplied', label: 'v1.1 · có văn bản pháp luật (GIẢ ĐỊNH, backend MVP chưa trả)', fileName: FILE_NAME,
    review: review('needs_attention', v11({
      findings: [{
        ...firstFinding,
        legal_references: [
          { legal_document_id: '00000000-0000-4000-8000-00000000d001', document_number: 'VĂN-BẢN-MẪU-001', article_number: '0', clause_number: null, source_url: 'https://example.invalid/van-ban-mau', corpus_version: 'dev-placeholder' },
          { legal_document_id: '00000000-0000-4000-8000-00000000d002', document_number: 'VĂN-BẢN-MẪU-002', article_number: '0', clause_number: '1', source_url: 'javascript:void(0)', corpus_version: 'dev-placeholder' },
        ],
      }, ...canonical.findings.slice(1)],
    })),
  },
  {
    // Reference-only passages (schema 1.1 `reference_passages`): one linked to a finding, one for a clause without a finding.
    id: 'v11-reference-passages', label: 'v1.1 · có tài liệu pháp luật tham khảo (chưa xác minh tính áp dụng)', fileName: FILE_NAME,
    review: review('needs_attention', v11({ reference_passages: devReferencePassages })),
  },
  { id: 'queued', label: 'Trạng thái · queued (chưa có báo cáo)', fileName: FILE_NAME, review: lifecycle('queued') },
  { id: 'processing', label: 'Trạng thái · processing (chưa có báo cáo)', fileName: FILE_NAME, review: lifecycle('processing') },
  { id: 'failed-pipeline', label: 'Trạng thái · failed · PIPELINE_ERROR', fileName: FILE_NAME, review: lifecycle('failed', 'PIPELINE_ERROR') },
  { id: 'failed-unreadable', label: 'Trạng thái · failed · DOCUMENT_UNREADABLE', fileName: FILE_NAME, review: lifecycle('failed', 'DOCUMENT_UNREADABLE') },
  { id: 'cancelled', label: 'Trạng thái · cancelled', fileName: FILE_NAME, review: lifecycle('cancelled', 'REVIEW_CANCELLED') },
]

export const DEV_NOTICE = 'Dữ liệu minh họa tổng hợp, không phải hợp đồng đã tải lên hay kết quả rà soát thật.'

/** `report` is the canonical example; `App.tsx` reads it to seed the saved-contract preview. */
export default { report: canonicalV11Example, scenarios: devScenarios }
