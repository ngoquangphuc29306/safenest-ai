// UI-only filter state. These URL parameters are not a backend API request.
export type SearchFilters = {
  districtIds: string[]
  minPrice: number | null
  maxPrice: number | null
  minArea: number | null
  maxArea: number | null
  amenities: string[]
  verifiedIdentity: boolean
  verifiedOwner: boolean
}

export const defaultSearchFilters: SearchFilters = {
  districtIds: ['hai-chau'],
  minPrice: 1500000,
  maxPrice: 3500000,
  minArea: 15,
  maxArea: 35,
  amenities: ['wifi', 'air-conditioner', 'washing-machine', 'flexible-hours', 'fridge', 'wardrobe'],
  verifiedIdentity: true,
  verifiedOwner: true,
}

export const districts = [
  { id: 'hai-chau', label: 'Hải Châu' },
  { id: 'thanh-khe', label: 'Thanh Khê' },
  { id: 'ngu-hanh-son', label: 'Ngũ Hành Sơn' },
  { id: 'son-tra', label: 'Sơn Trà' },
  { id: 'lien-chieu', label: 'Liên Chiểu' },
  { id: 'cam-le', label: 'Cẩm Lệ' },
] as const

export const amenityOptions = [
  { id: 'wifi', label: 'Wifi', icon: '⌁' },
  { id: 'air-conditioner', label: 'Điều hòa', icon: '❄' },
  { id: 'washing-machine', label: 'Máy giặt', icon: '▣' },
  { id: 'flexible-hours', label: 'Giờ giấc tự do', icon: '◷' },
  { id: 'fridge', label: 'Tủ lạnh', icon: '▤' },
  { id: 'wardrobe', label: 'Tủ quần áo', icon: '▥' },
] as const

const knownDistrictIds = new Set<string>(districts.map(({ id }) => id))
const knownAmenityIds = new Set<string>(amenityOptions.map(({ id }) => id))

function parseNumber(value: string | null): number | null {
  if (value === null) return null
  const number = Number(value)
  return Number.isFinite(number) && number >= 0 ? number : null
}

export function readSearchState(): { keyword: string; filters: SearchFilters } {
  const params = new URLSearchParams(window.location.search)
  if (params.get('ui_filters') !== '1') return { keyword: '', filters: defaultSearchFilters }
  return {
    keyword: params.get('ui_keyword') ?? '',
    filters: {
      districtIds: [...new Set(params.getAll('ui_district').filter((id) => knownDistrictIds.has(id)))],
      minPrice: parseNumber(params.get('ui_min_price')),
      maxPrice: parseNumber(params.get('ui_max_price')),
      minArea: parseNumber(params.get('ui_min_area')),
      maxArea: parseNumber(params.get('ui_max_area')),
      amenities: params.getAll('ui_amenity').filter((id) => knownAmenityIds.has(id)),
      verifiedIdentity: params.get('ui_verified_identity') === '1',
      verifiedOwner: params.get('ui_verified_owner') === '1',
    },
  }
}

export function writeSearchState(keyword: string, filters: SearchFilters) {
  const params = new URLSearchParams()
  params.set('ui_filters', '1')
  if (keyword.trim()) params.set('ui_keyword', keyword.trim())
  new Set(filters.districtIds.filter((id) => knownDistrictIds.has(id))).forEach((id) => params.append('ui_district', id))
  if (filters.minPrice !== null) params.set('ui_min_price', String(filters.minPrice))
  if (filters.maxPrice !== null) params.set('ui_max_price', String(filters.maxPrice))
  if (filters.minArea !== null) params.set('ui_min_area', String(filters.minArea))
  if (filters.maxArea !== null) params.set('ui_max_area', String(filters.maxArea))
  filters.amenities.forEach((id) => params.append('ui_amenity', id))
  if (filters.verifiedIdentity) params.set('ui_verified_identity', '1')
  if (filters.verifiedOwner) params.set('ui_verified_owner', '1')
  window.history.replaceState(null, '', `${window.location.pathname}?${params.toString()}`)
}
