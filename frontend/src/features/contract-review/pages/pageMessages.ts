import type { PageProcessingCode, PdfBuildErrorCode } from './errors.ts'
import { BACKEND_MAX_IMAGE_PIXELS, MAX_PAGES, MAX_PDF_BYTES } from './limits.ts'
import type { PageProblem, StartBlock } from './types.ts'

const MAX_MIB = MAX_PDF_BYTES / (1024 * 1024)
const MAX_MPX = BACKEND_MAX_IMAGE_PIXELS / 1_000_000

export const PAGE_PROBLEM_TEXT: Record<PageProblem, string> = {
  'unsupported-type':
    'Định dạng ảnh này chưa được hỗ trợ (ví dụ HEIC). Hãy chọn ảnh JPG hoặc PNG, hoặc đổi cài đặt máy ảnh sang định dạng tương thích nhất rồi chụp lại.',
  'empty-file': 'Tệp này trống. Hãy xóa trang này và chọn lại.',
  'decode-failed':
    'Không xử lý được ảnh này trên thiết bị này (ảnh có thể bị hỏng, chưa được hỗ trợ hoặc quá lớn so với bộ nhớ của thiết bị). Hãy thử xóa rồi thêm lại ảnh, hoặc chọn ảnh khác.',
}

export const START_BLOCK_TEXT: Record<StartBlock, string> = {
  'nothing-selected': 'Hãy chọn ít nhất một trang hợp đồng.',
  'page-problem': 'Có trang bị lỗi. Hãy xóa hoặc thay trang đó trước khi tiếp tục.',
  'thumbnails-pending': 'Đang chuẩn bị ảnh xem trước. Vui lòng đợi một chút.',
  'single-image-too-large': `Ảnh này vượt giới hạn tải lên (${MAX_MIB} MiB hoặc ${MAX_MPX} Mpx). Hãy chọn ảnh khác hoặc thêm trang để ghép thành PDF.`,
  'not-acknowledged': 'Hãy xác nhận thông báo trước khi tiếp tục.',
}

export const PROCESSING_ERROR_TEXT: Record<Exclude<PageProcessingCode, 'aborted'>, string> = {
  'decode-failed': 'Không đọc được một trang. Hãy xóa trang lỗi hoặc chọn lại ảnh.',
  'canvas-failed': 'Trình duyệt không xử lý được một trang ảnh. Hãy thử ảnh khác hoặc ít trang hơn.',
  'encode-failed': 'Không chuyển được một trang sang JPEG. Hãy thử lại hoặc chọn ảnh khác.',
}

export const PDF_BUILD_ERROR_TEXT: Record<Exclude<PdfBuildErrorCode, 'aborted'>, string> = {
  'no-pages': 'Chưa có trang nào để tạo PDF.',
  'too-many-pages': `Tối đa ${MAX_PAGES} trang. Hãy xóa bớt trang.`,
  'too-large': `PDF sau khi ghép vượt ${MAX_MIB} MiB. Hãy chọn ít trang hơn. Chưa có gì được tải lên.`,
  failed: 'Không tạo được PDF. Các trang vẫn được giữ, bạn có thể thử lại.',
}

export function notAddedText(names: readonly string[]): string {
  return `Chưa thêm: ${names.join(', ')}. Chỉ được tối đa ${MAX_PAGES} trang.`
}

export const UNSUPPORTED_MULTI_PAGE_TEXT =
  'Trình duyệt này chưa hỗ trợ ghép nhiều trang. Bạn vẫn có thể tải lên một tệp PDF hoặc một ảnh.'

export const LOW_RESOLUTION_TEXT = 'Ảnh có độ phân giải thấp, chữ có thể khó đọc. Nên chụp lại gần và rõ hơn.'

export const CAPACITY_FULL_TEXT = `Đã đủ ${MAX_PAGES} trang. Xóa một trang để thêm trang khác.`

export function moveAnnouncement(position: number, total: number): string {
  return `Trang đã chuyển đến vị trí ${position} trên ${total}.`
}

export function removeAnnouncement(position: number): string {
  return `Đã xóa trang ${position}.`
}

export const PREPARE_SETTLING_TEXT = 'Đang dừng…'

export const ACKNOWLEDGEMENT_HINT = 'Tích ô xác nhận để bắt đầu.'

export const PREPARE_CANCELLED_TEXT = 'Đã dừng tạo PDF. Các trang vẫn được giữ.'

export const UPLOAD_AMBIGUITY_NOTE =
  'Chưa xác nhận được kết quả tải lên. Hợp đồng có thể đã được tạo, hãy kiểm tra mục Hợp đồng trước khi thử lại.'
