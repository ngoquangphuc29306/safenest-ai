// Neutral Vietnamese display text for review reports. The coverage sentences mirror backend/app/services/coverage_text.py
// (owner decision U1): they describe SCREENING coverage and never claim that a clause is safe, lawful or verified.
import type {
  CoverageOutcome,
  CoverageQuoteScope,
  CoverageReason,
  CoverageSpan,
  FindingCategory,
  FindingSeverity,
  InputQuality,
  OverallRiskLevel,
  PreambleClass,
  QuoteStatus,
  ReviewErrorCode,
  ReviewStatus,
} from './types'

/** Product-owner-approved notice. Always shown with a report, next to the backend `disclaimer`. */
export const AI_NOTICE = 'Kết quả do AI hỗ trợ tạo ra, có thể chưa đầy đủ hoặc chính xác và không thay thế tư vấn pháp lý chuyên nghiệp.'

export const COVERAGE_SCOPE = 'Phạm vi sàng lọc: báo cáo chỉ xét các điều khoản hệ thống tách được từ văn bản OCR và không bảo đảm OCR đã đọc đủ toàn bộ hợp đồng. Sàng lọc không phải là xác minh pháp lý.'
export const LEGAL_VERIFICATION_NOT_PERFORMED = 'Chưa thực hiện xác minh pháp lý: báo cáo này không đối chiếu hợp đồng với văn bản pháp luật.'
export const NO_LEGAL_REFERENCES = 'Không có văn bản pháp luật nào được dẫn kèm cho điểm này.'
export const REFERENCE_HEADING = 'Tài liệu tham khảo — chưa xác minh tính áp dụng'
export const REFERENCE_NOTE = 'Đây là đoạn văn bản pháp luật hệ thống tìm thấy có thể liên quan đến điều khoản này. Chưa phải căn cứ pháp lý đã xác minh, chưa phải kết luận về hợp đồng của bạn và chưa được kiểm tra có áp dụng cho trường hợp của bạn hay không.'
export const REFERENCE_BADGE = 'Chưa xác minh tính áp dụng'
export const REFERENCE_SOURCE_CHECKED = 'Nội dung khớp bản lưu của hệ thống'
export const REFERENCE_STRUCTURE_PENDING = 'Cấu trúc đoạn này đang chờ rà soát'
export const REFERENCE_TRUNCATED = 'Đã rút gọn đoạn trích'
export const LEGACY_REPORT_NOTE = 'Đây là báo cáo phiên bản 1.0 nên không có phần chi tiết sàng lọc theo từng điều khoản (Coverage Ledger) của phiên bản mới. Điều này không cho biết điều khoản nào đã hoặc chưa được sàng lọc.'
export const NO_FINDINGS_NOTE = 'AI không chọn điểm nào để nhắc trong báo cáo này. Điều đó không có nghĩa là hợp đồng an toàn hoặc hợp pháp; hãy đọc kỹ nguyên văn.'

export const reviewStatusLabel: Record<ReviewStatus, string> = {
  queued: 'Đang chờ xử lý',
  processing: 'Đang xử lý',
  completed: 'Đã có báo cáo',
  needs_attention: 'Báo cáo cần bạn xem kỹ',
  failed: 'Không thể hoàn tất',
  cancelled: 'Đã hủy',
}

export const reviewStatusDescription: Record<ReviewStatus, string> = {
  queued: 'Yêu cầu đang được xếp hàng, kể cả khi hệ thống đang chờ thử lại. Thời gian chờ không cố định.',
  processing: 'Hệ thống đang đọc và rà soát hợp đồng. Không có phần trăm tiến độ hay thời gian ước tính.',
  completed: 'Rà soát đã kết thúc. Nội dung dưới đây chỉ là gợi ý để bạn hỏi lại, không phải kết luận pháp lý.',
  needs_attention: 'Rà soát đã kết thúc nhưng có nội dung bạn cần xem kỹ, ví dụ điều khoản chưa được sàng lọc đầy đủ hoặc bản đọc có thể chưa chính xác. Đây là một kết quả hợp lệ, không phải lỗi của ứng dụng.',
  failed: 'Rà soát không thể hoàn tất và không có báo cáo.',
  cancelled: 'Yêu cầu rà soát đã bị hủy và không có báo cáo.',
}

export const reviewErrorText: Record<ReviewErrorCode, string> = {
  // One backend code covers an unreadable scan AND a document the review does not process (too many pages, or a page that is too large).
  DOCUMENT_UNREADABLE: 'Không đọc được nội dung tài liệu, hoặc tài liệu có quá nhiều trang hay trang quá lớn để xử lý. Hãy thử một tệp rõ nét hơn hoặc ngắn hơn.',
  SCHEMA_VALIDATION_FAILED: 'Kết quả của hệ thống không đạt kiểm tra định dạng nên không được hiển thị.',
  LLM_TIMEOUT: 'Hệ thống AI không phản hồi kịp thời gian cho phép.',
  PIPELINE_ERROR: 'Đã xảy ra lỗi trong quá trình xử lý.',
  REVIEW_CANCELLED: 'Yêu cầu rà soát đã bị hủy.',
}

export const inputQualityText: Record<InputQuality, string> = {
  acceptable: 'Chất lượng bản đọc: chấp nhận được.',
  degraded: 'Chất lượng bản đọc: hạn chế. Một số nội dung có thể chưa được đọc đầy đủ hoặc chính xác.',
  unreadable: 'Tài liệu không đọc được.',
}

export const overallRiskText: Record<OverallRiskLevel, string> = {
  undetermined: 'Báo cáo không đánh giá mức rủi ro tổng thể của hợp đồng.',
  low: 'Mức rủi ro tổng thể do hệ thống cung cấp: thấp.',
  medium: 'Mức rủi ro tổng thể do hệ thống cung cấp: trung bình.',
  high: 'Mức rủi ro tổng thể do hệ thống cung cấp: cao.',
}

export const categoryLabel: Record<FindingCategory, string> = {
  deposit: 'Đặt cọc',
  termination: 'Chấm dứt hợp đồng',
  rent_and_fees: 'Giá thuê và chi phí',
  repair_and_damages: 'Sửa chữa và bồi thường',
  party_obligations: 'Nghĩa vụ các bên',
  contract_term: 'Thời hạn hợp đồng',
  unusual_clause: 'Điều khoản bất thường',
  other: 'Khác',
}

/** Attention levels as the backend defines them: they say what to ask about, not how risky the clause is. */
export const severityLabel: Record<FindingSeverity, string> = {
  high: 'Mức lưu ý cao',
  medium: 'Mức lưu ý trung bình',
  low: 'Mức lưu ý thấp',
  informational: 'Cần làm rõ',
}

export const quoteStatusLabel: Record<QuoteStatus, string> = {
  verified: 'Khớp với văn bản đã đọc',
  uncertain: 'Chưa chắc chắn, hãy đối chiếu bản gốc',
  unavailable: 'Không có trích đoạn',
}

export const outcomeLabel: Record<CoverageOutcome, string> = {
  risk_accepted: 'Có điểm cần làm rõ',
  risk_rejected: 'Gợi ý của AI bị loại',
  no_risk_selected: 'Chưa ghi nhận điểm cần chú ý',
  not_screened: 'Chưa được sàng lọc',
}

export const outcomeDescription: Record<CoverageOutcome, string> = {
  risk_accepted: 'Có điểm nên hỏi lại trước khi ký, dựa trên nội dung hợp đồng; chưa xác minh pháp lý.',
  risk_rejected: 'AI có gợi ý cho điều khoản này nhưng gợi ý bị loại vì không đạt kiểm tra tự động; điều khoản chưa được sàng lọc đầy đủ, hãy đọc kỹ nguyên văn.',
  no_risk_selected: 'AI không ghi nhận điểm cần chú ý theo danh mục hiện có; điều này không có nghĩa là điều khoản an toàn hay hợp pháp.',
  not_screened: 'Điều khoản chưa được sàng lọc; hãy đọc kỹ nguyên văn.',
}

export const reasonText: Record<CoverageReason, string> = {
  no_reasoner: 'Không có bước sàng lọc bằng AI cho điều khoản này.',
  source_blocked: 'Văn bản nguồn của điều khoản không dùng được để sàng lọc.',
  budget_exhausted: 'Đã hết giới hạn sàng lọc của báo cáo trước khi xét điều khoản này.',
  provider_error: 'Dịch vụ AI gặp lỗi khi sàng lọc điều khoản này.',
  unit_too_long: 'Một đoạn của điều khoản quá dài để sàng lọc trọn vẹn.',
  items_rejected: 'Có gợi ý của AI bị loại vì không đạt kiểm tra tự động đối chiếu với hợp đồng.',
  no_selectable_text: 'Điều khoản không có nội dung để sàng lọc, ví dụ chỉ có tiêu đề.',
  not_recorded: 'Không có dữ liệu về trạng thái sàng lọc của điều khoản này.',
  presentation_excluded: 'Một phần nội dung cảnh báo không hiển thị được do giới hạn trình bày.',
}

export const preambleText: Record<PreambleClass, string> = {
  none: 'Hợp đồng bắt đầu ngay bằng điều khoản đầu tiên.',
  title_only: 'Phần trước điều khoản đầu tiên là tiêu đề và không được sàng lọc.',
  party_details: 'Phần trước điều khoản đầu tiên là thông tin các bên; phần này không được sàng lọc và không được sao chép vào báo cáo.',
  substantive: 'Phần trước điều khoản đầu tiên có nội dung về quyền, nghĩa vụ hoặc số tiền nhưng không được sàng lọc; hãy đọc kỹ phần này trong hợp đồng gốc.',
  unclassified: 'Phần trước điều khoản đầu tiên chưa xác định được loại và không được sàng lọc; hãy đọc kỹ phần này trong hợp đồng gốc.',
}

export const quoteScopeLabel: Record<CoverageQuoteScope, string> = {
  clause: 'Nguyên văn cả điều khoản',
  first_segment: 'Chỉ đoạn đầu của điều khoản',
  none: 'Không có trích đoạn',
}

/** Distinct, sorted one-based pages of a clause's source segments (the block coordinates are for traceability only). */
export function segmentPages(segments: CoverageSpan[]): number[] {
  return [...new Set(segments.map((segment) => segment.page))].sort((a, b) => a - b)
}

/** Only absolute http(s) URLs become links; anything else coming from the API is shown as plain text. */
export function safeHttpUrl(value: string): string | null {
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

/** "2024-08-01" -> "01/08/2024"; anything that is not a plain ISO date -> null. */
export function formatDate(value: string | null | undefined): string | null {
  const match = typeof value === 'string' ? /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/.exec(value) : null
  return match ? `${match[3]}/${match[2]}/${match[1]}` : null
}

export function formatDateTime(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return new Intl.DateTimeFormat('vi-VN', { dateStyle: 'short', timeStyle: 'short' }).format(date)
}

/** A DOM id for a finding. The backend id is opaque, so it is reduced to a safe token. */
export function findingDomId(findingId: string): string {
  return `report-finding-${findingId.replace(/[^A-Za-z0-9_-]/g, '_')}`
}

export function hasReport(status: ReviewStatus): boolean {
  return status === 'completed' || status === 'needs_attention'
}
