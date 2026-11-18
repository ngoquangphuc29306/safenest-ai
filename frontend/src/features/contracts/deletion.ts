import { isApiError } from '../../lib/api/client.ts'

/** A 404 on DELETE means the contract is already gone (or never ours): treat it as success. */
export const isAlreadyGone = (error: unknown): boolean => isApiError(error) && error.status === 404

export const deletionConfirmText = (fileName: string): string =>
  `Xóa “${fileName}”? Hợp đồng và mọi báo cáo phân tích sẽ bị xóa và không thể khôi phục. Nếu hợp đồng đang được phân tích, quá trình đó sẽ dừng.`

export const DELETION_ACCEPTED_TEXT =
  'Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống.'
