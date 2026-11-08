import type { SavedContractRecord } from './types'
import type { ReviewResponse } from '../contract-review/types'

/** Development placeholders (synthetic). Keep separate from any future API response. */
export function createDevSavedContracts(review: ReviewResponse): SavedContractRecord[] {
  return [
    {
      id: 'dev-saved-contract-1',
      fileName: 'Hop_dong_mau_tong_hop.pdf',
      fileSizeLabel: '3.4 MB',
      savedAt: 'Hôm nay, 14:35',
      pageCount: 1,
      reviewStatus: review.status,
      review,
      isSample: true,
    },
    {
      id: 'dev-saved-contract-2',
      fileName: 'Hop_dong_phong_ghep_mau.pdf',
      fileSizeLabel: '2.8 MB',
      savedAt: '15/02/2025',
      pageCount: 2,
      reviewStatus: 'processing',
      isSample: true,
    },
    {
      id: 'dev-saved-contract-3',
      fileName: 'Hop_dong_KTX_mau.pdf',
      savedAt: '28/01/2025',
      pageCount: 3,
      isSample: true,
    },
  ]
}

export function createDevSavedReviewRecord(review: ReviewResponse): SavedContractRecord {
  return {
    id: 'dev-saved-review-preview',
    fileName: 'Hop_dong_mau_tong_hop.pdf',
    fileSizeLabel: '3.4 MB',
    savedAt: 'Vừa lưu · Bản xem trước',
    pageCount: 1,
    reviewStatus: review.status,
    review,
    isSample: true,
  }
}
