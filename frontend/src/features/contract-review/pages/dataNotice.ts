// 'demo' = owner-supplied short notice for the competition demo. It is NOT an approved privacy policy (G-PRIV stays blocked):
// only 'approved' (with a public https policyUrl) is releasable. Do not set 'approved' or invent a policyUrl here.
export type NoticeStatus = 'test-placeholder' | 'demo' | 'approved'
export interface DataNotice { status: NoticeStatus; paragraphs: readonly string[]; acknowledgementLabel: string; policyUrl: string | null }

// Make no claims about retention, security, sharing, deletion or legal compliance here: none of them is verified.
export const DATA_NOTICE: DataNotice = {
  status: 'demo',
  paragraphs: [
    'SAFENEST AI sử dụng tài liệu bạn tải lên để hỗ trợ đọc và phân tích các điều khoản trong hợp đồng thuê trọ.',
    'Nội dung hợp đồng có thể được xử lý bằng công nghệ AI và lưu trữ trong hệ thống để bạn xem lại kết quả phân tích.',
    'Vui lòng không tải lên tài liệu chứa thông tin nhạy cảm không cần thiết.',
  ],
  acknowledgementLabel: 'Tôi đã đọc và hiểu thông báo xử lý dữ liệu trên.',
  policyUrl: null,
}

function isPublicHttpsUrl(value: string | null): boolean {
  if (!value) return false
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && !/^(example\.|localhost$)/i.test(url.hostname) && !/(^|\.)example\.[a-z]+$/i.test(url.hostname)
  } catch {
    return false
  }
}

export function isNoticeReleasable(notice: DataNotice): boolean {
  return notice.status === 'approved' && notice.paragraphs.length > 0 && isPublicHttpsUrl(notice.policyUrl)
}
