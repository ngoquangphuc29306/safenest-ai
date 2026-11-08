import { api, isApiError } from '../../lib/api/client.ts'
import type { PublicRoom, RoomFilters, RoomPage, RoomSort } from './types'

const PAGE_SIZE = 100
const PAGE_LIMIT = 101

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
  // Public, anonymous endpoint: no token is passed, so no Authorization header is sent. Same messages as before the migration.
  let data: unknown
  try {
    data = (await api.get('/api/v1/rooms', { query: { limit: PAGE_SIZE, offset, sort, ...filters }, signal })).data
  } catch (error) {
    if (signal.aborted) throw error
    if (isApiError(error)) {
      if (error.kind === 'network') throw new Error('Không thể kết nối tới máy chủ SafeNest.', { cause: error })
      if (error.kind === 'invalid_response') throw new Error('Dữ liệu danh sách phòng không đúng định dạng API.', { cause: error })
      throw new Error(`Không thể tải danh sách phòng (HTTP ${error.status}).`, { cause: error })
    }
    throw error
  }
  return parseRoomPage(data)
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
