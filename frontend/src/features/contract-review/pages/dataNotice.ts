export type NoticeStatus = 'test-placeholder' | 'approved'
export interface DataNotice { status: NoticeStatus; paragraphs: readonly string[]; acknowledgementLabel: string; policyUrl: string | null }

// TEST-ONLY placeholder: G-PRIV is blocked until the owner supplies approved text and a policy URL. Make no claims here.
export const DATA_NOTICE: DataNotice = {
  status: 'test-placeholder',
  paragraphs: ['[THỬ NGHIỆM, CHƯA ĐƯỢC DUYỆT] Nội dung thông báo xử lý dữ liệu sẽ do chủ dự án cung cấp.'],
  acknowledgementLabel: '[THỬ NGHIỆM] Tôi đã đọc thông báo xử lý dữ liệu.',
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
