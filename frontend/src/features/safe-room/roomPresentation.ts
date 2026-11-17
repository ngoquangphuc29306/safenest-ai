// Display rules for public room data (pure). Only what the API returned is shown; an unknown value says it is unknown.
import type { PublicRoom, PublicRoomCost } from './types'

const UNKNOWN = 'Chưa công bố'
const vnd = (value: number) => `${new Intl.NumberFormat('vi-VN').format(value)} đ`

export const rentText = (rent: number) => `${vnd(rent)} / tháng`
export const depositText = (deposit: number | null) => (deposit === null ? UNKNOWN : vnd(deposit))
/** "25.50" -> "25.5 m²", "20.00" -> "20 m²". */
export const areaText = (area: string) => `${area.includes('.') ? area.replace(/0+$/, '').replace(/\.$/, '') : area} m²`
export const locationText = (room: Pick<PublicRoom, 'district' | 'province'>) => [room.district, room.province].filter(Boolean).join(', ')
export const availabilityText = (availability: string) => (availability === 'available' ? 'Còn phòng' : availability)

/** The calendar date the backend sent ("2026-11-05" or an ISO date-time), as dd/mm/yyyy; anything else is shown unchanged. */
export function dateText(value: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:T|$)/.exec(value)
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value
}

export function costText(cost: PublicRoomCost): string {
  if (cost.disclosure_status === 'not_applicable') return 'Không áp dụng'
  if (cost.disclosure_status === 'unknown' || cost.amount_vnd === null) return UNKNOWN
  return cost.billing_period ? `${vnd(cost.amount_vnd)} / ${cost.billing_period}` : vnd(cost.amount_vnd)
}
