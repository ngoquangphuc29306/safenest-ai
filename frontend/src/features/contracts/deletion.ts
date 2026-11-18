import { isApiError } from '../../lib/api/client.ts'
import type { SavedContractRecord } from './types.ts'

/** A 404 on DELETE means the contract is already gone (or never ours): treat it as success. */
export const isAlreadyGone = (error: unknown): boolean => isApiError(error) && error.status === 404

export const deletionConfirmText = (fileName: string): string =>
  `Xóa “${fileName}”? Hợp đồng và mọi báo cáo phân tích sẽ bị xóa và không thể khôi phục. Nếu hợp đồng đang được phân tích, quá trình đó sẽ dừng.`

export const DELETION_ACCEPTED_TEXT =
  'Đã nhận yêu cầu xóa. Hợp đồng và báo cáo không còn truy cập được; dữ liệu đang được xóa khỏi hệ thống.'

/** Next list after a page arrives: never resurrects a deleted id and never duplicates one already shown. */
export function mergePage(
  current: SavedContractRecord[], incoming: SavedContractRecord[], deleted: ReadonlySet<string>, replace: boolean,
): SavedContractRecord[] {
  const base = replace ? [] : current
  const seen = new Set(base.map((record) => record.id))
  return base.concat(incoming.filter((record) => !deleted.has(record.id) && !seen.has(record.id)))
}

/** Delete and "Tải thêm" are mutually exclusive, so paging offsets cannot shift under a pending delete. */
export const canStartDelete = (state: { loadingMore: boolean; removing: ReadonlySet<string> }, id: string): boolean =>
  !state.loadingMore && !state.removing.has(id)

export const canLoadMore = (
  state: { loading: boolean; loadingMore: boolean; hasMore: boolean; removing: ReadonlySet<string> },
): boolean => !state.loading && !state.loadingMore && state.hasMore && state.removing.size === 0

/** How many incoming records mergePage keeps; the paging offset must advance by this, not by the raw page size. */
export const keptCount = (incoming: SavedContractRecord[], deleted: ReadonlySet<string>): number =>
  incoming.filter((record) => !deleted.has(record.id)).length
