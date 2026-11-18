// Labels and the public-visibility rule for landlord listings. A moderation status is NOT public visibility (D7, D10).
import type { ListingSummary, VersionStatus } from '../../lib/api/landlordApi.ts'

export type RoomsTab = 'all' | 'draft' | 'pending_review' | 'approved' | 'rejected'

export const ROOMS_TABS: Array<{ id: RoomsTab; label: string }> = [
  { id: 'all', label: 'Tất cả' }, { id: 'draft', label: 'Nháp' }, { id: 'pending_review', label: 'Chờ duyệt' },
  { id: 'approved', label: 'Đã duyệt' }, { id: 'rejected', label: 'Bị từ chối' },
]

const LABELS: Record<VersionStatus, string> = {
  draft: 'Nháp', pending_review: 'Chờ duyệt', approved: 'Đã duyệt', rejected: 'Bị từ chối', withdrawn: 'Đã rút',
}

export function statusLabel(status: VersionStatus | null): string {
  return status === null ? 'Chưa có phiên bản' : LABELS[status]
}

export type VisibilityFields = Pick<ListingSummary, 'current_public_version_id' | 'landlord_visibility' | 'admin_blocked'>

/** Public only when a version is live AND the landlord shows it AND no admin block. Submitting never makes anything public. */
export function isPubliclyVisible(listing: VisibilityFields): boolean {
  return listing.current_public_version_id !== null && listing.landlord_visibility === 'visible' && !listing.admin_blocked
}

export function visibilityLabel(listing: VisibilityFields): string {
  if (listing.admin_blocked) return 'Bị quản trị viên ẩn'
  if (listing.landlord_visibility === 'hidden') return 'Đang ẩn'
  return isPubliclyVisible(listing) ? 'Đang hiển thị công khai' : 'Chưa hiển thị công khai'
}

export type VisibilityInput = VisibilityFields & { latest_version_status: VersionStatus | null }

/** Table A1.1: status label, explanation and the one button, decided in one place. A withdrawn or missing version behaves like a draft. */
export function visibilityControl(listing: VisibilityInput): { action: 'show' | 'hide' | null; buttonLabel: string | null; statusLabel: string; hint: string } {
  const statusLabel = visibilityLabel(listing)
  if (listing.admin_blocked) return { action: null, buttonLabel: null, statusLabel, hint: 'Tin bị quản trị viên tạm ẩn. Bạn không thể tự bật lại.' }
  const hidden = listing.landlord_visibility === 'hidden'
  const live = listing.current_public_version_id !== null
  const newerPending = live && listing.latest_version_status !== 'approved'
  const hint = !live
    ? (hidden ? 'Tin sẽ không hiển thị kể cả khi được duyệt.' : 'Tin sẽ hiển thị ngay khi được duyệt.')
    : newerPending
      ? (hidden ? 'Tin đang ẩn. Bản đã duyệt trước đó sẽ hiển thị lại khi bạn bấm "Hiển thị tin".' : 'Người thuê đang thấy bản đã duyệt trước đó; thay đổi mới chỉ hiển thị sau khi được duyệt.')
      : (hidden ? 'Tin đã được duyệt nhưng đang ẩn. Bấm "Hiển thị tin" để đăng công khai.' : 'Người thuê đang thấy tin này.')
  return hidden ? { action: 'show', buttonLabel: 'Hiển thị tin', statusLabel, hint } : { action: 'hide', buttonLabel: 'Ẩn tin', statusLabel, hint }
}

/** Withdrawn listings appear only under "Tất cả". */
export function matchesTab(tab: RoomsTab, status: VersionStatus | null): boolean {
  return tab === 'all' || status === tab
}

export interface StatusCounts { draft: number; pending_review: number; approved: number; rejected: number }
export function countByStatus(items: Array<Pick<ListingSummary, 'latest_version_status'>>): StatusCounts {
  const counts: StatusCounts = { draft: 0, pending_review: 0, approved: 0, rejected: 0 }
  for (const item of items) {
    const status = item.latest_version_status
    if (status === 'draft' || status === 'pending_review' || status === 'approved' || status === 'rejected') counts[status] += 1
  }
  return counts
}

export function formatCreatedDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat('vi-VN', { dateStyle: 'medium' }).format(date)
}

/** The stored availability as text. A new listing is created as 'available'; any other stored value is shown as it is, never relabelled. */
export function availabilityLabel(stored: string | undefined): string {
  return stored === undefined || stored === 'available' ? 'Còn phòng' : stored
}
