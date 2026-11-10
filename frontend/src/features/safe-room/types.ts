/** Public listing fields returned by the current rooms read implementation. */
export interface PublicRoom {
  listing_id: string
  title: string
  description: string
  province: string
  district: string | null
  rent_vnd: number
  deposit_vnd: number | null
  area_m2: string
  availability: string
  available_from: string | null
  amenities: string[]
  published_at: string
  images: PublicRoomImage[]
  costs: PublicRoomCost[]
}

export interface PublicRoomImage {
  display_order: number
  alt_text: string | null
}

export interface PublicRoomCost {
  cost_type: string
  disclosure_status: 'specified' | 'unknown' | 'not_applicable'
  amount_vnd: number | null
  billing_period: string | null
  notes: string | null
}

export interface RoomPage {
  items: PublicRoom[]
  limit: number
  offset: number
  has_more: boolean
}

export type RoomSort = 'newest' | 'rent_asc' | 'rent_desc'

export interface RoomFilters {
  province?: string
  min_rent_vnd?: number
  max_rent_vnd?: number
  min_area_m2?: number
  max_area_m2?: number
}
