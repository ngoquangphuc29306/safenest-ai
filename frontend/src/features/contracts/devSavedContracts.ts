import type { SavedContractRecord } from './types'
import type { ReportPreviewData } from '../contract-review/types'

/** Figma-only demo data. Keep separate from any future API response. */
export function createDevSavedContracts(report: ReportPreviewData): SavedContractRecord[] {
  return [
    {
      id: 'figma-saved-contract-1',
      fileName: 'Hop_dong_thue_tro_LienChieu_v1.pdf',
      fileSizeLabel: '3.4 MB',
      savedAt: 'Hôm nay, 14:35',
      pageCount: 4,
      auditStatus: 'moderate_risk',
      auditStatusLabel: 'Rủi ro vừa phải',
      auditSummary: 'Cảnh báo 2 bẫy cọc và phụ phí',
      previewBarWidth: 68,
      previewReport: { ...report, fileName: 'Hop_dong_thue_tro_LienChieu_v1.pdf' },
    },
    {
      id: 'figma-saved-contract-2',
      fileName: 'Hop_dong_phong_ghep_HoaKhanh.pdf',
      fileSizeLabel: '2.8 MB',
      savedAt: '15/02/2025',
      pageCount: 2,
      auditStatus: 'safe',
      auditStatusLabel: 'Đạt chuẩn an toàn',
      auditSummary: 'Điều khoản minh bạch, đã được rà soát.',
      previewBarWidth: 92,
    },
    {
      id: 'figma-saved-contract-3',
      fileName: 'Hop_dong_KTX_BachKhoa.pdf',
      savedAt: '28/01/2025',
      pageCount: 3,
    },
  ]
}

export function createDevSavedReviewRecord(report: ReportPreviewData): SavedContractRecord {
  return {
    id: 'dev-saved-review-preview',
    fileName: report.fileName,
    fileSizeLabel: '3.4 MB',
    savedAt: 'Vừa lưu · Bản xem trước',
    pageCount: 4,
    auditStatus: 'moderate_risk',
    auditStatusLabel: 'Dữ liệu minh họa',
    auditSummary: 'Nội dung báo cáo mẫu từ Figma; không phải kết quả phân tích thật.',
    previewBarWidth: 68,
    previewReport: report,
  }
}
