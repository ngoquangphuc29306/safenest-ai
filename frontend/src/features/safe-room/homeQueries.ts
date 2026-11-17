// Tenant Home -> SafeRoom. The backend list (GET /api/v1/rooms) filters by exact province/district, rent, deposit and area
// ranges, availability and amenities; it has NO free-text search and cannot filter by room type (that lives in the description).
// So the Home search box is a province search and every quick category is a rent or area range: nothing here pretends to
// filter by something the API cannot do.
import type { RoomFilters } from './types'

export const HOME_ROOM_LIMIT = 5

/** The text typed on Home as the SafeRoom province filter (exact match on the backend, at most 100 characters). */
export function homeSearchFilters(text: string): RoomFilters {
  const province = text.trim().replace(/\s+/g, ' ').slice(0, 100)
  return province ? { province } : {}
}

export const HOME_CATEGORIES: ReadonlyArray<{ label: string; icon: 'home' | 'wallet' | 'area'; filters: RoomFilters }> = [
  { label: 'Tất cả phòng', icon: 'home', filters: {} },
  { label: 'Dưới 2 triệu', icon: 'wallet', filters: { max_rent_vnd: 2_000_000 } },
  { label: '2 – 4 triệu', icon: 'wallet', filters: { min_rent_vnd: 2_000_000, max_rent_vnd: 4_000_000 } },
  { label: 'Từ 4 triệu', icon: 'wallet', filters: { min_rent_vnd: 4_000_000 } },
  { label: 'Từ 25 m²', icon: 'area', filters: { min_area_m2: 25 } },
]

const vnd = (value: number) => `${new Intl.NumberFormat('vi-VN').format(value)} đ`

/** One short text per active filter, shown above the SafeRoom list so an applied filter is never invisible. */
export function describeFilters(filters: RoomFilters): string[] {
  const texts: string[] = []
  if (filters.province) texts.push(`Tỉnh/thành: ${filters.province}`)
  if (filters.min_rent_vnd !== undefined) texts.push(`Giá từ ${vnd(filters.min_rent_vnd)}`)
  if (filters.max_rent_vnd !== undefined) texts.push(`Giá đến ${vnd(filters.max_rent_vnd)}`)
  if (filters.min_area_m2 !== undefined) texts.push(`Diện tích từ ${filters.min_area_m2} m²`)
  if (filters.max_area_m2 !== undefined) texts.push(`Diện tích đến ${filters.max_area_m2} m²`)
  return texts
}
