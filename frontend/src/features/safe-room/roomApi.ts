import type { PublicRoom, RoomFilters, RoomPage, RoomSort } from './types'

const PAGE_SIZE = 100
const PAGE_LIMIT = 101
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, '') ?? ''

function createRoomsUrl(sort: RoomSort, filters: RoomFilters, offset: number): string {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), sort })
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  return `${API_BASE_URL}/api/v1/rooms?${query.toString()}`
}

function isPublicRoom(value: unknown): value is PublicRoom {
  if (!value || typeof value !== 'object') return false
  const room = value as Record<string, unknown>
  return typeof room.listing_id === 'string'
    && typeof room.title === 'string'
    && typeof room.description === 'string'
    && typeof room.province === 'string'
    && (typeof room.district === 'string' || room.district === null)
    && typeof room.rent_vnd === 'number'
    && Number.isFinite(room.rent_vnd)
    && typeof room.area_m2 === 'string'
    && Array.isArray(room.images)
}

function parseRoomPage(value: unknown): RoomPage {
  if (!value || typeof value !== 'object') throw new Error('Dữ liệu danh sách phòng không hợp lệ.')
  const page = value as Record<string, unknown>
  if (!Array.isArray(page.items) || !page.items.every(isPublicRoom) || typeof page.has_more !== 'boolean') {
    throw new Error('Dữ liệu danh sách phòng không đúng định dạng API.')
  }
  return page as unknown as RoomPage
}

async function getRoomPage(sort: RoomSort, filters: RoomFilters, offset: number, signal: AbortSignal): Promise<RoomPage> {
  let response: Response
  try {
    response = await fetch(createRoomsUrl(sort, filters, offset), {
      signal,
      headers: { Accept: 'application/json' },
    })
  } catch (error) {
    if (signal.aborted) throw error
    throw new Error('Không thể kết nối tới máy chủ SafeNest.', { cause: error })
  }

  if (!response.ok) throw new Error(`Không thể tải danh sách phòng (HTTP ${response.status}).`)
  return parseRoomPage(await response.json())
}

/** Loads the documented offset pages to calculate a count from all fetched public listings. */
export async function fetchPublicRooms(sort: RoomSort, filters: RoomFilters, signal: AbortSignal): Promise<PublicRoom[]> {
  const rooms: PublicRoom[] = []
  for (let pageIndex = 0; pageIndex < PAGE_LIMIT; pageIndex += 1) {
    const page = await getRoomPage(sort, filters, pageIndex * PAGE_SIZE, signal)
    rooms.push(...page.items)
    if (!page.has_more) return rooms
  }
  throw new Error('Danh sách vượt quá giới hạn phân trang hiện tại.')
}
