import roomOneImage from '../assets/home-figma-1.png'
import roomTwoImage from '../assets/home-figma-2.png'
import { districts, type SearchFilters } from './searchFilters'

// Frontend-only examples from the Home/Figma artwork. These are not published listings.
export type RoomFixture = {
  id: string
  image: string
  imageAlt: string
  description: string
  address: string
  note: string
  details: string
  price: number
  districtId: string
  area: number
  capacity: number | null
  roomType: string | null
  deposit: number | null
  electricityPrice: number | null
  waterPrice: number | null
  internetPrice: number | null
  ownerName: string | null
  ownerPhone: string | null
  amenities: string[]
  verifiedIdentity: boolean
  verifiedOwner: boolean
}

export const roomFixtures: RoomFixture[] = [
  { id: 'figma-room-one', image: roomOneImage, imageAlt: 'Minh họa phòng trọ có gác lửng', description: 'Phòng gác lửng mẫu', address: 'Hải Châu, Đà Nẵng (mẫu)', note: 'Thông tin minh họa', details: 'Phòng có gác lửng và cửa sổ trong ảnh minh họa. Thông tin này chỉ phục vụ kiểm thử giao diện.', price: 2000000, districtId: 'hai-chau', area: 20, capacity: 2, roomType: 'Phòng có gác', deposit: 2000000, electricityPrice: null, waterPrice: null, internetPrice: null, ownerName: null, ownerPhone: null, amenities: ['wifi', 'air-conditioner', 'parking', 'kitchen', 'bathroom', 'flexible-hours'], verifiedIdentity: true, verifiedOwner: true },
  { id: 'figma-room-two', image: roomTwoImage, imageAlt: 'Minh họa phòng trọ có cửa sổ', description: 'Phòng có cửa sổ mẫu', address: 'Hải Châu, Đà Nẵng (mẫu)', note: 'Thông tin minh họa', details: 'Phòng có cửa sổ và không gian sáng trong ảnh minh họa. Thông tin này chỉ phục vụ kiểm thử giao diện.', price: 2500000, districtId: 'hai-chau', area: 28, capacity: 2, roomType: 'Phòng đơn', deposit: null, electricityPrice: null, waterPrice: null, internetPrice: null, ownerName: null, ownerPhone: null, amenities: ['wifi', 'parking', 'bathroom', 'fridge'], verifiedIdentity: true, verifiedOwner: true },
]

export const previewRoomFixtures: RoomFixture[] = [
  ...roomFixtures,
  { id: 'preview-room-three', image: roomOneImage, imageAlt: 'Ảnh phòng minh họa được dùng lại cho phòng mẫu thứ ba', description: 'Phòng xem thử thứ ba', address: 'Thanh Khê, Đà Nẵng (mẫu)', note: 'Ảnh dùng lại để xem thử', details: 'Phòng thứ ba dùng lại ảnh minh họa vì dự án hiện chỉ có hai ảnh phòng. Thông tin này không phải tin đăng thật.', price: 3000000, districtId: 'thanh-khe', area: 24, capacity: 1, roomType: 'Phòng đơn', deposit: null, electricityPrice: null, waterPrice: null, internetPrice: null, ownerName: null, ownerPhone: null, amenities: ['wifi', 'flexible-hours'], verifiedIdentity: false, verifiedOwner: false },
]

export function filterRoomFixtures(rooms: RoomFixture[], keyword: string, filters: SearchFilters): RoomFixture[] {
  const query = keyword.trim().toLocaleLowerCase('vi-VN')
  if (filters.minPrice !== null && filters.maxPrice !== null && filters.minPrice > filters.maxPrice) return []
  if (filters.minArea !== null && filters.maxArea !== null && filters.minArea > filters.maxArea) return []
  return rooms.filter((room) => {
    const districtName = districts.find(({ id }) => id === room.districtId)?.label ?? ''
    if (query && !`${districtName} ${room.price}`.toLocaleLowerCase('vi-VN').includes(query)) return false
    if (filters.districtIds.length && !filters.districtIds.includes(room.districtId)) return false
    if (filters.minPrice !== null && room.price < filters.minPrice) return false
    if (filters.maxPrice !== null && room.price > filters.maxPrice) return false
    if (filters.minArea !== null && room.area < filters.minArea) return false
    if (filters.maxArea !== null && room.area > filters.maxArea) return false
    if (!filters.amenities.every((amenity) => room.amenities.includes(amenity))) return false
    if (filters.verifiedIdentity && !room.verifiedIdentity) return false
    if (filters.verifiedOwner && !room.verifiedOwner) return false
    return true
  })
}
