import type { DevReviewPreview } from './types'

/** Illustrative Figma copy only. Never used by the production review flow. */
const devReviewPreview: DevReviewPreview = {
  processing: {
    fileName: 'Hop_dong_thue_tro_LienChi.pdf',
    fileSummary: '3.4 MB • 4 trang scan màu',
    status: 'processing',
    steps: [
      {
        id: 'ocr',
        title: 'Nhận diện ký tự quang học (OCR đa trang)',
        detail: 'Hoàn thành 100% • 1.842 từ',
        state: 'completed',
      },
      {
        id: 'clauses',
        title: 'Phân loại & đối chiếu điều khoản',
        detail: 'Bóc tách 14 điều mục quan trọng',
        state: 'completed',
      },
      {
        id: 'law-match',
        title: 'So khớp dữ liệu luật nhà ở hiện hành',
        detail: 'Đang quét Nghị định 95/2024/NĐ-CP',
        state: 'active',
        progressPercent: 86,
      },
      {
        id: 'report',
        title: 'Tổng hợp báo cáo',
        detail: 'Sẵn sàng xuất sau bước 3',
        state: 'pending',
      },
    ],
  },
  report: {
    fileName: 'Hop_dong_thue_tro_LienChi.pdf',
    previewDisclaimer: 'Dữ liệu minh họa từ Figma. Đây không phải hợp đồng đã tải lên hay kết quả rà soát AI thực tế.',
    findings: [
      {
        id: 'deposit',
        severity: 'high',
        label: 'BẤT TIỀN CỌC',
        clause: 'Điều 5.2',
        quote: '“Bên thuê đơn phương chấm dứt hợp đồng trước hạn dưới mọi hình thức đều mất 100% tiền cọc 4.000.000đ và phải bồi thường thêm 1 tháng tiền nhà.”',
        explanationTitle: 'Đánh giá bất lợi từ SafeNest AI:',
        explanation: 'Điều khoản áp dụng cơ chế phạt chồng phạt vi phạm nguyên tắc công bằng trong giao dịch dân sự, buộc bên hoàn toàn quyền được bảo trước theo luật định của bên thuê.',
        legalBasis: 'Điều 328 & Điều 428 Bộ luật Dân sự 2015; Nghị quyết 01/2019/NQ-HĐTP của Hội đồng Thẩm phán TANDTC về mức phạt vi phạm và bồi thường thiệt hại.',
      },
      {
        id: 'electricity',
        severity: 'medium',
        label: 'GIÁ ĐIỆN VƯỢT QUY ĐỊNH',
        clause: 'Điều 7.1',
        quote: '“Tiền điện thu 4.500đ/kWh, chủ nhà có quyền điều chỉnh tùy theo giá thị trường mà không cần thông báo trước.”',
        explanationTitle: 'Đánh giá chênh lệch chi phí:',
        explanation: 'Mức thu 4.500đ/kWh cao hơn quy định bậc thang bán lẻ nhà nước áp dụng cho đối tượng sinh viên. Quyền tự ý tăng giá gây rủi ro đội chi phí phí.',
        legalBasis: 'Quyết định số 2941/QĐ-BCT và Thông tư 25/2018/TT-BCT của Bộ Công Thương về định mức bán lẻ điện cho người thuê nhà để ở.',
      },
      {
        id: 'handover',
        severity: 'informational',
        label: 'ĐIỀU KHOẢN ĐẠT CHUẨN AN TOÀN',
        clause: 'Điều 4 & Phụ lục',
        quote: '',
        explanationTitle: 'Bàn giao hiện trạng & Danh mục tài sản',
        explanation: 'Hợp đồng đã có bảng kiểm kê chi tiết linh kiện nội thất, điều hòa inverter và cam kết lập biên bản bàn giao ảnh chụp thực tế vào ngày nhận phòng.',
        safeClause: true,
      },
    ],
  },
}

export default devReviewPreview
